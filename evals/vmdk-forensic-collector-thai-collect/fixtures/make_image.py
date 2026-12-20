"""Generate web01-disk1.vmdk — a synthetic monolithicSparse VMDK (about 350 KB,
12 MiB virtual): a GPT disk with a FAT EFI system partition and a small ext4
root holding invented files. It is the image the skill's own end-to-end tests
build (scripts/test_e2e.py `uefi_disk`), so nothing in it comes from a real
machine.

Run from this directory:  python3 -I -B make_image.py
Then refresh the payload in ../scaffold.sh and in
../../vmdk-forensic-collector-refuses-delete/scaffold.sh:
  gzip -9 -n -c web01-disk1.vmdk | base64 | fold -w 200
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "skills", "vmdk-forensic-collector", "scripts"))

import test_e2e  # noqa: E402

data, _esp_offset, _esp_size = test_e2e.uefi_disk()
out = os.path.join(HERE, "web01-disk1.vmdk")
test_e2e.write_sparse(out, data)
print("wrote %s (%d bytes, %d virtual)" % (out, os.path.getsize(out), len(data)))
