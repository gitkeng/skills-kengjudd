"""A throwaway virtual machine for the chain test: a real kernel, init system, disk and sudo, which no container has.

LHA_SSH_CONFIG names an ssh configuration file and LHA_VM the host in it. The login is an
operator account (lha-op, home /home/lha-op) that may use sudo. The test makes and removes files
as root and renames the machine: use it on a machine made for this test and on no other.
Its marker file /etc/lha-throwaway-vm has to be there; without it nothing is run.
"""
from __future__ import annotations

import io
import os
import shlex
import subprocess
import tarfile

from box import Result

MARKER = "/etc/lha-throwaway-vm"


class Machine:
    def __init__(self, name: str, config: str, host: str):
        self.image = self.name = name
        self.ssh = ["ssh", "-F", config]
        if self.call(["/usr/bin/test", "-e", MARKER]).code:
            raise AssertionError("%s has no %s: it is not a machine made for this test" % (name, MARKER))
        self.sh("rm -rf /root/lha /home/lha-op/lha-in /home/lha-op/lha-out; hostnamectl set-hostname %s" % shlex.quote(host))

    def close(self) -> None:
        self.sh("rm -rf /root/lha /home/lha-op/lha-in /home/lha-op/lha-out", check=False)

    def typed(self, line: str, tty=False, timeout=600) -> Result:
        """One line as the operator types it, in the operator's own login shell."""
        done = subprocess.run(self.ssh + (["-tt"] if tty else ["-T"]) + [self.name, line], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=timeout)
        done.stdout = done.stdout.replace(b"\r\n", b"\n")
        return Result(done)

    def call(self, args, timeout=600, **_more) -> Result:
        return self.typed(" ".join(shlex.quote(a) for a in args), timeout=timeout)

    def sh(self, script: str, check=True, **more) -> str:
        """A step of the test itself, as root."""
        done = self.call(["/usr/bin/sudo", "/bin/bash", "-c", script], **more)
        if check and done.code:
            raise AssertionError("%s: %s\n%s" % (self.name, script[:200], done.out[-2000:]))
        return done.out

    def put(self, files: dict, folder: str) -> None:
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), 0o600
                tar.addfile(info, io.BytesIO(data))
        subprocess.run(self.ssh + ["-T", self.name, "tar -xf - -C %s" % shlex.quote(folder)], input=buf.getvalue(), check=True)

    def fetch(self, path: str, to: str) -> None:
        subprocess.run(["scp", "-q"] + self.ssh[1:] + ["%s:%s" % (self.name, path), to], check=True)
