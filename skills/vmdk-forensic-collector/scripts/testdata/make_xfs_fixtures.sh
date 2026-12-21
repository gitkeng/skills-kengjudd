#!/bin/sh
# Builds the XFS test images used by test_xfs.py. Not run by the tests: the images it produced
# are stored next to this file (xfs-*.fixture.gz). Rebuild only when the fixtures must change.
#
# Needs Docker with a privileged container (loop mount of XFS by a real Linux kernel), e.g.:
#   docker run --rm --privileged -v "$PWD:/fx" alpine:3.20 sh /fx/make_xfs_fixtures.sh
# then, on the host:  python3 -I -B pack_xfs_fixture.py xfs-*.img
# Variants: xfs-v5 (mkfs 6.8 defaults: bigtime, nrext64, rmapbt), xfs-rocky8 (RHEL/Rocky 8 style:
# no bigtime/nrext64/rmapbt, 8 KiB directory blocks), xfs-v4 (no CRC), xfs-dirty (log not clean).
# Ground truth (*.truth.tsv) is written by the kernel's view of the mounted filesystem
# (stat, sha256sum, readlink), never by the code under test.
set -eu
apk add -q xfsprogs xfsprogs-extra attr >/dev/null
cd /fx
MNT=/mnt/x
mkdir -p "$MNT"

populate() {
  m=$1
  mkdir -p "$m/etc" "$m/var/log" "$m/big" "$m/huge" "$m/opt/app"
  printf 'root:x:0:0:root:/root:/bin/sh\n' > "$m/etc/passwd"
  printf 'hello\n' > "$m/etc/motd"
  : > "$m/etc/empty"
  printf 'x' > "$m/opt/app/one"
  seq 1 3000 | head -c 4095 > "$m/opt/app/s4095"
  seq 7 3000 | head -c 4096 > "$m/opt/app/s4096"
  seq 9 3000 | head -c 4097 > "$m/opt/app/s4097"
  seq 1 300000 | head -c 1048576 > "$m/opt/app/onemeg"
  printf 'thai name\n' > "$m/opt/app/ไฟล์ทดสอบ.txt"
  printf 'space\n' > "$m/opt/app/with space.txt"
  long=$(printf 'n%.0s' $(seq 1 255))
  printf 'long\n' > "$m/opt/app/$long"
  ln -s ../etc/passwd "$m/opt/app/short-link"
  tgt=$(printf 'd%.0s' $(seq 1 1000))
  ln -s "/very/$tgt/target" "$m/opt/app/long-link"
  ln "$m/etc/passwd" "$m/opt/app/hardlink-to-passwd"
  mknod "$m/opt/app/chardev" c 1 3
  mkfifo "$m/opt/app/fifo"
  # many extents with holes: btree-format data fork
  i=0
  while [ $i -lt 1200 ]; do
    yes "frag block $i" | head -c 4096 | dd of="$m/var/log/frag.log" bs=4096 count=1 seek=$((i * 2)) conv=notrunc 2>/dev/null
    i=$((i + 1))
  done
  # preallocated (unwritten) range followed by written data
  xfs_io -f -c "falloc 0 1m" -c "pwrite -S 0x41 65536 4096" "$m/var/log/prealloc" >/dev/null
  # sparse file: data at 0 and at 10 MiB
  printf 'start' > "$m/var/log/sparse"
  printf 'end' | dd of="$m/var/log/sparse" bs=1 seek=10485760 conv=notrunc 2>/dev/null
  # attribute fork (moves the data fork boundary)
  printf 'xattr-owner\n' > "$m/etc/withattr"
  setfattr -n user.small -v hello "$m/etc/withattr"
  setfattr -n user.big -v "$(head -c 3000 /dev/zero | tr '\0' 'x')" "$m/etc/withattr"
  # directory formats: block (~40), leaf (~300), node (~1500)
  i=0; while [ $i -lt 40 ]; do : > "$m/opt/app/f$i"; i=$((i + 1)); done
  i=0; while [ $i -lt 300 ]; do printf "%d\n" $i > "$m/big/file-with-a-longer-name-$i"; i=$((i + 1)); done
  i=0; while [ $i -lt 1500 ]; do : > "$m/huge/entry-number-$i"; i=$((i + 1)); done
  # deletions
  printf 'gone\n' > "$m/etc/deleted-me"; rm "$m/etc/deleted-me"
  i=0; while [ $i -lt 100 ]; do rm "$m/big/file-with-a-longer-name-$((i * 3))"; i=$((i + 1)); done
  # timestamps
  touch -d '2001-02-03 04:05:06' "$m/etc/motd"
  touch -d '1965-06-07 08:09:10' "$m/etc/passwd"
}

truth() {
  m=$1; out=$2
  (cd "$m" && find . | sort | while IFS= read -r p; do
     s=$(stat -c '%i	%f	%s	%h	%u	%g	%Y' "$p")
     h=""; t=""
     if [ -L "$p" ]; then t=$(readlink "$p")
     elif [ -f "$p" ]; then h=$(sha256sum "$p" | cut -d' ' -f1); fi
     printf '%s\t%s\t%s\t%s\n' "${p#.}" "$s" "$h" "$t"
   done) > "$out"
}

build() {
  name=$1; shift
  rm -f "$name.img"; truncate -s 320M "$name.img"
  mkfs.xfs -q -L "$name" "$@" "$name.img"
  mount -o loop "$name.img" "$MNT"
  populate "$MNT"
  sync
  truth "$MNT" "$name.truth.tsv"
  umount "$MNT"
  xfs_info "$name.img" > "$name.xfs_info.txt" 2>&1 || true
  xfs_logprint -t "$name.img" 2>/dev/null | head -20 > "$name.logprint.txt" || true
  echo "built $name"
}

build xfs-v5 -m bigtime=1
build xfs-rocky8 -m bigtime=0,reflink=1,rmapbt=0 -i sparse=1,nrext64=0 -n size=8192
build xfs-v4 -m crc=0 -n ftype=1 || echo "v4 not mountable here; skipped"

# dirty log: changes committed to the log but the filesystem shut down without a checkpoint
rm -f xfs-dirty.img; truncate -s 320M xfs-dirty.img
mkfs.xfs -q -L xfs-dirty xfs-dirty.img
mount -o loop xfs-dirty.img "$MNT"
mkdir "$MNT/before"; printf 'flushed\n' > "$MNT/before/a"; sync
xfs_io -x -c "shutdown -f" "$MNT" >/dev/null 2>&1 || true
mkdir "$MNT/after" 2>/dev/null || true
umount "$MNT" || umount -l "$MNT"
xfs_logprint -t xfs-dirty.img 2>/dev/null | head -20 > xfs-dirty.logprint.txt || true
echo "built xfs-dirty"
