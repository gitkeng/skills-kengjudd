"""Packs an image made by make_xfs_fixtures.sh into a small fixture file for test_xfs.py.

Run on the host after the Docker step:  python3 -I -B pack_xfs_fixture.py /path/to/xfs-v5.img ...
For NAME.img it reads NAME.truth.tsv, NAME.xfs_info.txt and (when present) NAME.logprint.txt
from the same folder and writes NAME.fixture.xz next to this script.

Format (inside xz): one JSON line {"size", "block", "count", "xfs_info", "logprint", "truth"}
then ``count`` records of 8-byte big-endian block index + ``block`` bytes. Blocks that are all
zero are not stored. Standard library only.
"""
import json
import lzma
import os
import struct
import sys

BLOCK = 4096


def pack(img: str) -> str:
    base = img[:-4] if img.endswith(".img") else img
    name = os.path.basename(base)

    def text(suffix):
        p = base + suffix
        return open(p, encoding="utf-8").read() if os.path.isfile(p) else ""

    recs = []
    with open(img, "rb") as f:
        i = 0
        while True:
            b = f.read(BLOCK)
            if not b:
                break
            if any(b):
                recs.append(struct.pack(">Q", i) + b.ljust(BLOCK, b"\0"))
            i += 1
    head = {"size": os.path.getsize(img), "block": BLOCK, "count": len(recs),
            "xfs_info": text(".xfs_info.txt"), "logprint": text(".logprint.txt"), "truth": text(".truth.tsv")}
    out = os.path.join(os.path.dirname(os.path.realpath(__file__)), name + ".fixture.xz")
    with lzma.open(out, "wb", preset=9) as z:
        z.write(json.dumps(head).encode() + b"\n")
        for r in recs:
            z.write(r)
    return out


if __name__ == "__main__":
    for a in sys.argv[1:]:
        p = pack(a)
        print("%s  %d bytes" % (p, os.path.getsize(p)))
