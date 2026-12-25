"""Throwaway containers for the tests of the runner, and packages to run in them.

A container has no network. The root of a container is an overlay, which the runner
refuses to read, so the folders of the host it reads are volumes of their own.
Everything made here is named lha-test-* and removed by close().
"""
from __future__ import annotations

import datetime
import hashlib
import io
import os
import re
import subprocess
import sys
import tarfile
import time
import uuid

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), os.path.dirname(HERE)]
from lha import grammar, kit  # noqa: E402

RUNNER = os.environ.get("LHA_RUNNER") or os.path.join(kit.KIT_DIR, kit.RUNNER_FILE)
OLD = {"centos:5", "centos:6"}
IMAGES = ("centos:5", "centos:6", "centos:7", "rockylinux:8", "rockylinux:9", "debian:11-slim", "debian:12-slim",
          "ubuntu:20.04", "ubuntu:24.04")
VOLUMES = ("/etc", "/var", "/home", "/root", "/srv", "/opt", "/tmp", "/usr/local", "/boot")
WORK = "/root/lha"
NONCE = "5b1e0c9a7f3d42e8a6c4b2d09e8f7a61"
START = ["/usr/bin/env", "-i", "PATH=/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL=C", "TZ=UTC0", "HOME=/", "/bin/bash"]


def stamp(days=0.0) -> str:
    at = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days)
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


class Result:
    def __init__(self, done):
        self.code, self.out = done.returncode, done.stdout.decode("latin-1")

    def line(self, start: str) -> str:
        return next((ln for ln in self.out.split("\n") if ln.startswith(start)), "")


class Box:
    def __init__(self, image: str, *options, volumes=VOLUMES, runner=None, host="web01"):
        self.image, self.name = image, "lha-test-%s" % uuid.uuid4().hex[:10]
        self.kit_files = {n: d for n, d in kit.read_dir(kit.KIT_DIR).items() if n not in (kit.LIST_FILE, kit.RUNNER_FILE)}
        with open(runner or RUNNER, "rb") as fh:
            self.kit_files[kit.RUNNER_FILE] = fh.read()
        self.kit = kit.Kit("", dict(self.kit_files))
        args = ["docker", "run", "-d", "--rm", "--init", "--network", "none", "--name", self.name, "--hostname", host]
        args += ["--platform", "linux/amd64"] if image in OLD else []
        for v in volumes:
            args += ["-v", v]
        subprocess.run(args + list(options) + [image, "/bin/sleep", "3000"], check=True, stdout=subprocess.DEVNULL)
        self.sh("mkdir -m 700 %s" % WORK)

    def close(self) -> None:
        subprocess.run(["docker", "rm", "-f", "-v", self.name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def call(self, args, timeout=300, tty=False, user=None) -> Result:
        head = ["docker", "exec"] + (["-t"] if tty else []) + (["-u", user] if user else []) + [self.name]
        return Result(subprocess.run(head + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     timeout=timeout))

    def sh(self, script: str, check=True, **more) -> str:
        done = self.call(["/bin/bash", "-c", script], **more)
        if check and done.code:
            raise AssertionError("%s: %s\n%s" % (self.image, script[:200], done.out[-2000:]))
        return done.out

    def put(self, files: dict, folder: str) -> None:
        """files: relative name -> bytes, owned by root, below a folder that is there."""
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            dirs = sorted({os.path.dirname(n) for n in files if "/" in n})
            for d in dirs:
                info = tarfile.TarInfo(d)
                info.type, info.mode, info.mtime = tarfile.DIRTYPE, 0o700, int(time.time())
                tar.addfile(info)
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size, info.mode, info.mtime = len(data), 0o600, int(time.time())
                tar.addfile(info, io.BytesIO(data))
        subprocess.run(["docker", "exec", "-i", self.name, "tar", "-xf", "-", "-C", folder], input=buf.getvalue(), check=True)

    def get(self, path: str) -> dict:
        """Every regular file below a folder of the container."""
        got = subprocess.run(["docker", "cp", "%s:%s" % (self.name, path), "-"], check=True, stdout=subprocess.PIPE).stdout
        with tarfile.open(fileobj=io.BytesIO(got)) as tar:
            return {m.name.split("/", 1)[1]: tar.extractfile(m).read() for m in tar if m.isreg() and "/" in m.name}

    # ---- a package

    def package(self, folder="s0", mode="probe", steps=None, spec=None, kit_files=None, **ticket) -> str:
        """A package folder under the work directory; steps: step lines without their first field."""
        stage = {"probe": "s0", "quick": "s1", "full": "s1", "gap": "s2-1"}[mode]
        if spec is None and steps is None:
            spec = self.kit_files["specs/%s.spec" % mode]
        elif spec is None:
            spec = ("lha-spec/1\tstage=%s\tsteps=%d\n" % (stage, len(steps)) + "".join("step\t%s\n" % s for s in steps)).encode("latin-1")
        files = dict(self.kit_files, **(kit_files or {}))
        sums = kit.Kit("", files).sums()
        values = {k.name: k.default for k in grammar.TICKET_KEYS if k.default != ""}
        values.update(grammar.STAGE_FIGURES[mode])
        values.update({
            "nonce": NONCE, "case": "case-0001", "host": "web01", "expect-hostname": "web01", "stage": stage, "mode": mode,
            "built": stamp(-1), "not-after": stamp(1), "plan": "0" * 64, "spec": hashlib.sha256(spec).hexdigest(),
            "spec-bytes": len(spec), "kit-version": "1.0.0", "kit": hashlib.sha256(sums).hexdigest(), "grant": ["C5", "C7"],
            "declared": ["audit-halt:no", "exec-audit:no"], "max-starts": 292 if mode == "probe" else 1500, "max-timer-starts": 350,
            "max-steps": spec.count(b"\nstep\t"), "max-read-kib": 2097152, "max-load-pct": 1000, "preserve-since": stamp(-30)[:8] + "01T00:00:00Z"})
        values.update({k.replace("_", "-"): v for k, v in ticket.items()})
        lines = []
        for key in grammar.TICKET_KEYS:
            got = values.get(key.name, "")
            for v in got if isinstance(got, (list, tuple)) else [] if got in ("", None) else [got]:
                lines.append("%s=%s" % (key.name, v))
        text = ("\n".join(lines) + "\n").encode("latin-1")
        tree = {"kit/" + n: d for n, d in files.items()}
        tree.update({"kit/SHA256SUMS": sums, "ticket": text, "spec": spec})
        tree["SHA256SUMS"] = "".join("%s  %s\n" % (hashlib.sha256(tree[n]).hexdigest(), n) for n in ("kit/SHA256SUMS", "spec", "ticket")).encode()
        self.sh("mkdir -m 700 %s/%s" % (WORK, folder))
        self.put(tree, "%s/%s" % (WORK, folder))
        return "%s/%s" % (WORK, folder)

    def line(self, folder="s0", *args, out="out") -> list:
        return START + ["%s/%s/kit/lha-collect.sh" % (WORK, folder)] + (["--out", "%s/%s" % (WORK, out)] if out else []) + list(args)

    def run(self, folder="s0", *args, out="out", **more) -> Result:
        return self.call(self.line(folder, *args, out=out), **more)

    def pack(self, *args, folder="s0", out="out") -> Result:
        return self.call(START + ["%s/%s/kit/lha-collect.sh" % (WORK, folder), "pack", "%s/%s" % (WORK, out)] + list(args))

    def bundle(self, out="out") -> dict:
        folder = self.sh("cd %s/%s && ls -d b*-s*[0-9]" % (WORK, out)).split()[0]
        return self.get("%s/%s/%s" % (WORK, out, folder))


def steps(tree: dict) -> dict:
    """step id -> [(part, status, note, exit, signal)] by the end records; a begin without an end is 'open'."""
    out = {}
    for ln in tree["STEPS.tsv"].decode("latin-1").split("\n"):
        c = ln.split("\t")
        if c[0] == "B":
            out.setdefault(c[2], {})[int(c[3])] = ("open", "", "", "")
        elif c[0] == "E":
            out.setdefault(c[2], {})[int(c[3])] = (c[4], c[12], c[5], c[6])
    return out


def supplements(tree: dict) -> dict:
    return {(c[2], int(c[3])): c[4:] for c in (ln.split("\t") for ln in tree["STEPS.tsv"].decode("latin-1").split("\n")) if c[0] == "S"}


def members(tree: dict, step: str) -> dict:
    """path -> status of the rows of one step in FILES.tsv."""
    rows = [ln.split("\t") for ln in tree.get("FILES.tsv", b"").decode("latin-1").split("\n") if ln]
    return {r[8]: r[3] for r in rows if r[0] == step}


def values(line: str) -> dict:
    return dict(re.findall(r"([a-z0-9-]+)=(\S+)", line))
