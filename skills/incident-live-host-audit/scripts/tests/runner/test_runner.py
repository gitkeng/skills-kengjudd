#!/usr/bin/env python3
"""The runner in containers: python3 -I -B scripts/tests/runner/test_runner.py [--full] [--image NAME] [TEST...]

Without a switch: every test on one modern image, in under a minute. --full: the nine
images, four at a time, and a table at the end. Every test has a container of its own, without a
network. Faults are made in the container (another program, another file, another
/proc/loadavg), or in the table of the package; the runner has no switch for tests.
What needs a booted machine (a real kernel's audit, systemd as process 1, journald) is not here.
"""
import collections
import concurrent.futures
import csv
import hashlib
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import box                                                  # noqa: E402
import make_bundles as mk                                   # noqa: E402
import test_receive as receive                              # noqa: E402
from box import NONCE, WORK, Box, members, steps, supplements, values      # noqa: E402
from lha import cards, grammar, kit                         # noqa: E402

IMAGE = os.environ.get("LHA_IMAGE", "ubuntu:24.04")
TAG = "b%s" % NONCE[:8]
SLOW = 4 if IMAGE in box.OLD else 1          # the two old images run under emulation
CORPUS = r"""
set -C; set +B; set -f; export LC_ALL=C; IFS=$' \t\n'
. /tmp/c/part.sh
under_mount() { [ "$1" = lines ] && load_lines "$2"; }
KIT=/tmp/c/kit; WORK=/root/lha
load_tables || { echo NOTABLES; exit 1; }
n=0; bad=0
while read -r id rest; do
  [ -d /tmp/c/corpus/$id ] || continue
  d=/tmp/c/corpus/$id; want=''; read -r want < $d/expect
  RULE=''; AT=''
  if load_ticket $d/ticket && load_spec $d/spec; then got=accept; else got=$RULE; fi
  n=$((n+1))
  [ "$got" = "$want" ] || { echo "$id want=$want got=$got line=$AT"; bad=$((bad+1)); }
done < /tmp/c/corpus/index.tsv
echo "bash $BASH_VERSION rows=$n bad=$bad"
"""
# Everything below the folders of the root but the kernel's trees and the work folder: name, type, mode,
# owner, size, and both times of change. The time of the last read is left out: reading may move it.
LISTING = ("cd /; for d in *; do case $d in (proc|sys|dev) ;; (*) for t in '' -c; do "
           "ls -lAnR $t --time-style=full-iso /$d 2>/dev/null; done ;; esac; done | sed -e '\\,^%s,,/^$/d' -e '/ lha$/d'" % WORK)


def step(ident, template, serves="B-21", needs="none", **params) -> str:
    return "\t".join(["id=" + ident, "template=" + template, "serves=" + serves, "needs=" + needs]
                     + ["%s=%s" % x for x in params.items()])


def fake(body: str) -> bytes:
    return ("#!/bin/bash\n" + body + "\n").encode()


def table(**deadlines) -> dict:
    """The kit's table with other deadlines: template id -> seconds."""
    lines = kit.read_dir(kit.KIT_DIR)["templates.tsv"].decode("latin-1").split("\n")
    head = lines[0].split("\t")
    for n, ln in enumerate(lines):
        c = ln.split("\t")
        if len(c) == len(head) and c[1].replace("-", "_") in deadlines:
            c[head.index("deadline")] = str(deadlines[c[1].replace("-", "_")])
            lines[n] = "\t".join(c)
    return {"templates.tsv": "\n".join(lines).encode("latin-1")}


class Case(unittest.TestCase):
    maxDiff = 4000

    def box(self, *options, **more) -> Box:
        b = Box(IMAGE, *options, **more)
        self.addCleanup(b.close)
        return b

    def tool(self, b, name, body):
        """A program of the tests in place of the host's own."""
        b.put({name: fake(body)}, "/usr/bin")
        b.sh("chown 0:0 /usr/bin/{0}; chmod 755 /usr/bin/{0}; rm -f /bin/{0} /sbin/{0} /usr/sbin/{0} 2>/dev/null; "
             "[ -e /usr/bin/{0} ] || exit 1".format(name) if not self.merged(b) else
             "rm -f /usr/sbin/{0}; chown 0:0 /usr/bin/{0}; chmod 755 /usr/bin/{0}".format(name))

    def needs_find(self, b):
        if "yes" not in b.sh("[ -x /usr/bin/find ] && echo yes || true"):
            self.skipTest("this image has no find: the runner cannot list a folder on it")

    @staticmethod
    def merged(b) -> bool:
        return b.sh("[ -L /bin ] && echo yes || echo no").strip() == "yes"

    def start(self, b, *args, **more):
        """The runner on a terminal of its own, in a thread. Its result comes from .result()."""
        pool = concurrent.futures.ThreadPoolExecutor(1)
        self.addCleanup(pool.shutdown)
        return pool.submit(b.run, *args, tty=True, **more)

    def wait_for(self, b, test, seconds=40):
        end = time.time() + seconds * SLOW
        while time.time() < end:
            if b.sh(test + " && echo yes || true", check=False).strip().endswith("yes"):
                return
            time.sleep(0.3)
        self.fail("did not come: " + test)

    def begun(self, b, ident, out="out"):
        self.wait_for(b, "grep -q $'^B\\t[0-9]*\\t%s\\t' %s/%s/b*/STEPS.tsv 2>/dev/null" % (ident, WORK, out))

    RUNNERS = ("for p in /proc/[0-9]*; do c=$(tr '\\0' ' ' 2>/dev/null < $p/cmdline); case \"$c\" in "
               "(*'/bin/bash '[/]root/lha/*lha-collect.sh*) echo ${p#/proc/};; esac; done 2>/dev/null")

    def group(self, b) -> str:
        """The process group of the terminal the runner stands in."""
        return b.sh("p=$(%s); set -- $p; s=$(cat /proc/$1/stat); set -- ${s##*) }; echo $3" % self.RUNNERS).strip()

    def full(self, b, lines, **more):
        more.setdefault("kit_files", {})
        return b.package("s1", "full", steps=lines, **more)

    def intact(self, b, tree, out="out"):
        """Both lists agree with the files, and the archive holds the folder."""
        folder = b.sh("cd %s/%s && ls -d b*-s*[0-9]" % (WORK, out)).split()[0]
        rows = [ln.split("  ", 1) for ln in tree["MANIFEST.sha256"].decode("latin-1").split("\n") if ln]
        self.assertEqual({r for _, r in rows}, set(n for n in tree if not n.endswith(".err") or tree[n]) - {"MANIFEST.sha256"})
        for digest, name in rows:
            self.assertEqual(hashlib.sha256(tree[name]).hexdigest(), digest, name)
        path = b.sh("ls %s/%s/%s.tar*" % (WORK, out, folder)).strip()
        got = subprocess.run(["docker", "exec", b.name, "cat", path], check=True, stdout=subprocess.PIPE).stdout
        with tarfile.open(fileobj=io.BytesIO(got)) as tar:
            packed = {m.name.split("/", 1)[1]: tar.extractfile(m).read() for m in tar if m.isreg()}
        self.assertEqual({n: d for n, d in packed.items()}, tree)


class Loader(Case):
    def test_corpus(self):
        """The accept and refuse table of the ticket and the spec, in this bash."""
        b = self.box()
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-I", "-B", os.path.join(os.path.dirname(HERE), "corpus.py"), tmp], check=True,
                           stdout=subprocess.DEVNULL)
            files = {}
            for d, _, names in os.walk(tmp):
                for n in names:
                    with open(os.path.join(d, n), "rb") as fh:
                        files["corpus/" + os.path.relpath(os.path.join(d, n), tmp)] = fh.read()
        text = b.kit_files[kit.RUNNER_FILE].decode()
        parts = re.split(r"(?m)^(?=#@region )", text)
        regions = "".join(p for p in parts if p.split()[1] in ("confine", "loader", "gates"))
        self.assertTrue(regions)
        files["part.sh"] = regions.encode()
        files.update({"kit/" + n: d for n, d in b.kit_files.items()})
        b.sh("mkdir /tmp/c")
        for start in ("corpus/", ""):
            b.put({n: d for n, d in files.items() if n.startswith("corpus/") == bool(start)}, "/tmp/c")
        out = b.sh(CORPUS, timeout=600)
        self.assertRegex(out, r"rows=1[0-9][0-9] bad=0\s*\Z")


class Timer(Case):
    def test_many_watchers(self):
        """A watcher that is stopped at once ends at once, in both forms, every time, and leaves no program behind."""
        b = self.box()
        text = b.kit_files[kit.RUNNER_FILE].decode()
        parts = {p.split()[1]: p for p in re.split(r"(?m)^(?=#@region )", text) if p.startswith("#@region")}
        b.sh("mkdir /tmp/t")
        b.put({"part.sh": (parts["timer"] + re.search(r"(?ms)^num\(\) \{.*?^\}\n", text).group()).encode()}, "/tmp/t")
        out = b.sh("cd /tmp/t; mkfifo f; . ./part.sh; F_DL=''; F_INT=''; trap 'F_INT=1' INT TERM; trap 'F_DL=1' USR1; self; ME=$SP; exec 9<> f; "
                   "for FORM in fifo sleep; do n=0; m=0; while [ $n -lt 300 ]; do a=$SECONDS; arm 250 $$ 1 term-kill 5; disarm; "
                   "d=$((SECONDS - a)); [ $d -le $m ] || m=$d; n=$((n + 1)); done; echo $FORM longest=$m; done; "
                   "grep -al '^/bin/sleep.250' /proc/[0-9]*/cmdline | wc -l", timeout=280)
        self.assertRegex(out, r"fifo longest=[0-3]\nsleep longest=[0-3]\n0\s*\Z")

    def test_interrupt_many_times(self):
        """The interrupt reaches the program and the runner in one moment, again and again: the run always ends."""
        b = self.box()
        self.tool(b, "ip", Signals.HANG)
        self.full(b, [step("k1-neigh", "ip", obj="neigh"), step("k2-rule", "ip", obj="rule")])
        for n in range(6):
            run = self.start(b, "s1", out="o%d" % n, timeout=60 * SLOW)
            self.begun(b, "k1-neigh", "o%d" % n)
            time.sleep(0.07 * n)
            b.sh("kill -INT -- -" + self.group(b))
            run.result()
            self.assertEqual(steps(b.bundle("o%d" % n))["k1-neigh"][0][0], "open")


class Probe(Case):
    def test_probe_changes_nothing_else_and_is_taken_in(self):
        """AC-R06 (fifo), AC-R14, AC-R23: a probe, the host before and after it, its form, and receive.py on its bundle."""
        ws = receive.Expect("test_form_and_flags")
        ws.issue = lambda ident="p-" + "1" * 16, **more: receive.Base.issue(ws, ident, runner=self.runner(), **more)
        self.addCleanup(ws.doCleanups)
        ws.setUp()
        self.addCleanup(ws.tearDown)
        folder = os.path.join(ws.dir, "02_packages", "p-" + "1" * 16, "package")
        b = self.box(host=mk.HOST)
        b.sh("mkdir -m 700 %s/s0; printf 'a\\n' > /etc/cron.d/one; mkdir -p /etc/cron.d; printf 'b\\n' > /etc/cron.d/two; printf 'c\\n' > /tmp/one" % WORK, check=False)
        tree = {}
        for d, _, names in os.walk(folder):
            for n in names:
                with open(os.path.join(d, n), "rb") as fh:
                    tree[os.path.relpath(os.path.join(d, n), folder)] = fh.read()
        b.put(tree, WORK + "/s0")
        before, package = b.sh(LISTING), b.sh("ls -lAR %s/s0" % WORK)
        self.assertIn("cron.d", before)
        done = b.run()
        self.assertEqual(done.code, 0, done.out[-1500:])
        self.assertEqual(b.sh(LISTING), before, "the host changed outside the output folder")
        self.assertEqual(b.sh(self.RUNNERS + "; ls %s; ls %s/s0" % (WORK, WORK)).split(), ["out", "s0", "SHA256SUMS", "kit", "spec", "ticket"])
        self.assertEqual(b.sh("ls -lAR %s/s0" % WORK), package, "the package changed")
        self.assertNotRegex(done.out, r"line \d+:|command not found|syntax error")
        # what the screen and the card share
        with open(os.path.join(kit.KIT_DIR, "..", "..", "catalogues", "screen.tsv"), encoding="utf-8") as fh:
            rows = list(csv.DictReader((ln for ln in fh if not ln.startswith("#")), delimiter="\t", quoting=csv.QUOTE_NONE))
        seen = [r["key"] for r in rows if any(self.form(r["form"]).fullmatch(ln.split(" psi-")[0]) for ln in done.out.split("\n"))]
        for r in rows:
            if r["kind"] == "gate" and r["key"] not in ("load-not-measured", "kit"):
                self.assertIn(r["key"], seen, done.out)
        for key in ("hostclock", "end-by", "skipped-load", "manifest0", "manifest"):
            self.assertIn(key, seen)
        self.end_by(done, tree, "probe")
        out = b.bundle()
        self.intact(b, out)
        self.assertEqual(b.sh("cat %s/out/b0a1b2c3d-s0.summary" % WORK).split("\n"), [ln for ln in done.out.split("\n")])
        self.operands(out)
        path = os.path.join(ws.tmp, "b.tar.gz")
        name = b.sh("ls %s/out/*.tar*" % WORK).strip()
        subprocess.run(["docker", "cp", "%s:%s" % (b.name, name), path], check=True, stdout=subprocess.DEVNULL)
        text = ws.ingest(path)
        self.assertRegex(text, r"run +complete")
        self.assertIn("match in both directions", text)
        self.assertIn("counts against it: nothing", text)
        self.assertEqual(ws.record()["problems"], [])

    @staticmethod
    def runner() -> bytes:
        with open(box.RUNNER, "rb") as fh:
            return fh.read()

    @staticmethod
    def form(text: str):
        """The form of a line as a pattern: <a|b|c> one of these words, <n> a number or unset, <...> any text."""
        def one(m):
            word = m.group(1)
            return "(?:%s)" % "|".join("[^ ]+" if x in ("names",) else re.escape(x) for x in word.split("|")) if "|" in word and "n" not in word.split("|") \
                else ".+"
        return re.compile("".join(one(re.match(r"<([^<>]+)>", p)) if p.startswith("<") else re.escape(p) for p in re.split(r"(<[^<>]+>)", text)))

    def end_by(self, done, tree, mode, withhold=False):
        """The line END BY and the step card give one figure."""
        release = kit.Kit("", {n[4:]: d for n, d in tree.items() if n.startswith("kit/")})
        ticket = grammar.parse_ticket(tree["ticket"])
        order = release.order(grammar.parse_spec(tree["spec"], release), mode)
        want = cards.run_time(release, order, ticket["max-wall"], 5, 30, withhold)["total"]
        self.assertRegex(done.line("END BY:"), r" \+ %d s\Z" % want)

    def operands(self, tree):
        """Each file that a step reports as read stands in the argument list of one of its starts."""
        for ident in steps(tree):
            given = b"".join(d for n, d in tree.items() if re.fullmatch(r"raw/%s(-\d+)?\.cmd" % re.escape(ident), n)).decode("latin-1").replace("\nif=", "\n").split("\n")
            for path, status in members(tree, ident).items():
                if status == "-" or status == "collected":
                    self.assertTrue(path in given or "./" + path.split("/")[-1] in given or "if=./" + path.split("/")[-1] in given or "\\" in path or any("copy" in g or "/files/" in g for g in given),
                                    "%s: %s is not in %s" % (ident, path, given[:20]))

    def test_quick_figure_withholding_and_pack(self):
        """AC-R24: the quick spec with --no-pack; a withheld output of the ticket and one of the pack line; one pack only."""
        b = self.box()
        b.sh("printf 'root:x:0:0::/root:/bin/bash\\n' >/dev/null; printf 'ls -l /srv\\n' > /root/.bash_history")
        b.package("s1", "quick", withhold=["q-access"], max_starts=405, max_timer_starts=550)
        done = b.run("s1", "--no-pack")
        self.assertEqual(done.code, 0, done.out[-1500:])
        self.end_by(done, {n: d for n, d in b.get(WORK + "/s1").items()}, "quick", withhold=True)
        self.assertEqual(b.sh("ls %s/out | grep -c tar || true" % WORK).strip(), "0")
        first = b.bundle()
        self.assertTrue(first["raw/q-hist-admin.out"])
        self.assertNotIn(b"q-access.out", first["MANIFEST0.sha256"])
        self.assertIn("FAILED: pack step=q-nosuch", b.pack("--withhold", "q-nosuch", folder="s1").out)
        done = b.pack("--withhold", "q-hist-admin", folder="s1")
        self.assertEqual(done.code, 0, done.out)
        for ident in ("q-hist-admin", "q-access"):
            self.assertRegex(done.out, r"WITHHELD: step=%s file=raw/%s\.out bytes=\d+ withheld=yes" % (ident, ident))
        tree = b.bundle()
        self.assertNotIn("raw/q-hist-admin.out", tree)
        self.assertNotIn("raw/q-access.out", tree)
        self.assertIn("MANIFEST0.sha256", tree["WITHHELD.tsv"].decode())      # it held the hash of a small file
        self.assertNotIn("MANIFEST0.sha256", tree)
        self.intact(b, tree)
        self.assertIn(b"q-access", b.sh("ls %s/out/withheld" % WORK).encode())
        self.assertIn("FAILED: pack done", b.pack(folder="s1").out)

    def test_dry_run_starts_nothing(self):
        """AC-R24: --dry-run prints the vector of every step; nothing is written and no program started."""
        b = self.box()
        b.package()
        before = b.sh(LISTING + "; ls -lAR %s" % WORK)
        done = b.run("s0", "--dry-run", out=None)
        self.assertEqual(done.code, 0, done.out[-1000:])
        self.assertEqual(b.sh(LISTING + "; ls -lAR %s" % WORK), before)
        lines = [ln for ln in done.out.split("\n") if "\t" in ln]
        self.assertGreater(len(lines), 25)
        self.assertTrue(all(re.match(r"p-env\t|[a-z0-9][a-z0-9.-]*\t/", ln) for ln in lines), lines[:5])
        self.assertNotIn("HOSTCLOCK", done.out)


class Patterns(Case):
    def test_only_the_listed_lines_leave_the_host(self):
        """A settings file gives the lines of its directive list and no other; the password file gives classes and days, never a hash."""
        b = self.box()
        secret = "Zq9" + "xW" * 8
        b.sh("mkdir -p /etc/ssh; printf 'PermitRootLogin no\\n# note %s\\nMyThing %s\\n' > /etc/ssh/sshd_config; "
             "echo 'ann:$6$abc$%s:20770:0:99999:7:::' >> /etc/shadow; echo 'lok:!:20771:0:99999:7:::' >> /etc/shadow" % (secret, secret, secret))
        b.package(mode="quick", steps=[step("q-1", "cfg-get", "B-43", set="c-sshd", dset="sshd"), step("q-2", "pw-age", "B-39")])
        done = b.run()
        self.assertEqual(done.code, 0, done.out[-1500:])
        tree = b.bundle()
        self.assertEqual(tree["raw/q-1.out"], b"/etc/ssh/sshd_config:1:PermitRootLogin no\n")
        rows = {r.split(b"\t")[0]: r.split(b"\t") for r in tree["raw/q-2.out"].split(b"\n") if r}
        self.assertEqual((rows[b"ann"][1:4], rows[b"lok"][1:4]), ([b"set", b"6", b"20770"], [b"locked", b"-", b"20771"]))
        self.assertNotIn(secret.encode(), b"".join(tree.values()))


class Names(Case):
    def test_every_file_belongs_to_a_step(self):
        """The whole full baseline: what a step writes carries that step's id, whatever its template is called, so the reader accepts every file."""
        from lha import bundle as reader
        release = kit.load()
        shipped = release.shipped("full").steps
        b = self.box()
        b.package("s1", "full", expect_hostname="web01")
        self.assertEqual(b.run("s1", timeout=300 * SLOW).code, 0)
        tree = b.bundle()
        known = {s.id for s in shipped} | {i for i in steps(tree)} | reader.RUNNER | reader.SOMETIMES
        self.assertLessEqual({s.id for s in shipped}, set(steps(tree)))
        self.assertEqual([n for n in tree if n.startswith(("raw/", "files/", "logs/")) and reader.place(n, known) is None], [])
        self.assertIn("raw/f-proc-env.out", tree)


class Refusals(Case):
    def test_start_forms(self):
        """AC-R17 (b), AC-R20: what stops a start before anything is written."""
        b = self.box()
        b.package()
        b.package("s1", "full", steps=[step("k1-addr", "ip", obj="addr")], expect_hostname="web09")
        b.package("bad", max_wall="10x")
        for name in ("extra", "kitbit", "specbit", "none"):
            b.package(name)
        b.sh("cd %s; echo x > extra/more; printf '\\n' >> kitbit/kit/sets.tsv; printf '\\n' >> specbit/spec; mkdir there; mkdir -m 777 wide" % WORK)
        line = b.line()
        cases = [
            (line[:6] + ["LHA_CLEAN=1", "MARKER_X=1"] + line[6:], "FAILED: environment name=MARKER_X", 1),
            (b.line("s1", out="o1"), "FAILED: hostname host=web01 ticket=web09", 1),
            (b.line("bad", out="o2"), "FAILED: ticket ", 1),
            (b.line("extra", out="o3"), "FAILED: package folder entry=more", 1),
            (b.line("kitbit", out="o4"), "FAILED: ticket hash file=kit/sets.tsv", 1),
            (b.line("specbit", out="o5"), "FAILED: ticket hash file=spec", 1),
            (b.line("none", out="there"), "FAILED: out exists", 1),
            (line[:-1] + ["/srv/out"], "FAILED: workdir runner outside", 1),
            (line[:-1] + ["out"], "FAILED: workdir runner outside", 1),
            (line + ["--fast"], "usage: ", 2),
        ]
        for args, want, code in cases:
            done = b.call(args)
            self.assertIn(want, done.out[-1500:])
            self.assertEqual(done.code, code, want)
        self.assertEqual(b.sh("cd %s; ls -d o* 2>/dev/null; ls -A there wide /srv" % WORK).split(), ["/srv:", "there:", "wide:"])
        b.sh("chmod 770 " + WORK)
        self.assertRegex(b.run().out, r"FAILED: workdir parent=/root/lha owner=0 mode=770")
        b.sh("chmod 700 %s; printf '/opt/x.so\\n' > /etc/ld.so.preload" % WORK)
        self.assertIn("FAILED: preload undeclared=/opt/x.so", b.run().out)
        b.sh("rm /etc/ld.so.preload", check=False)
        self.assertEqual(b.sh("cd %s; ls -d o* 2>/dev/null || true" % WORK), "")

    def test_filesystem_and_second_runner(self):
        """AC-R13 (b): a filesystem type that is not taken. Two runners at a time."""
        b = self.box("--tmpfs", "/root:mode=700,exec", volumes=[v for v in box.VOLUMES if v != "/root"])
        b.package()
        self.assertIn("FAILED: space type=tmpfs", b.run().out)
        b = self.box()
        self.tool(b, "ip", "trap '' TERM; while :; do :; done")
        self.full(b, [step("k1-addr", "ip", obj="addr")])
        first = self.start(b, "s1")
        self.begun(b, "k1-addr")
        self.assertRegex(b.run("s1", out="o2").out, r"FAILED: second runner pid=\d+")
        first.result()


class Signals(Case):
    HANG = ('case "$*" in\n*addr*) trap "" TERM; while :; do :; done ;;\n*neigh*) while :; do :; done ;;\n'
            '*rule*) echo one; exit 0 ;;\nesac')

    def deadlines(self, drop_fifo: bool):
        b = self.box()
        self.tool(b, "ip", self.HANG)
        self.tool(b, "rpm", 'trap "" TERM; echo part; while :; do :; done')
        b.sh("mkdir -p /var/lib/rpm; [ -s /var/lib/rpm/rpmdb.sqlite ] || echo x > /var/lib/rpm/rpmdb.sqlite")
        if drop_fifo:
            b.sh("rm -f /usr/bin/mkfifo /bin/mkfifo")
        self.full(b, [step("k1-addr", "ip", obj="addr"), step("k2-neigh", "ip", obj="neigh"), step("k3-rpm", "pkg-rpm", "B-60"),
                      step("k4-rule", "ip", obj="rule")], kit_files=table(ip=2, pkg_rpm=2))
        done = b.run("s1")
        self.assertEqual(done.code, 0, done.out[-1500:])
        self.assertIn("GATE timer form=" + ("sleep" if drop_fifo else "fifo"), done.out)
        tree = b.bundle()
        got = steps(tree)
        self.assertEqual((got["k1-addr"][0][0], got["k1-addr"][0][3]), ("timeout", "9"), got["k1-addr"])
        self.assertEqual((got["k2-neigh"][0][0], got["k2-neigh"][0][3]), ("timeout", "15"), got["k2-neigh"])
        self.assertEqual(got["k3-rpm"][0][0], "timeout")
        self.assertRegex(got["k3-rpm"][0][1], r"left-running pid=\d+")
        self.assertEqual(got["k4-rule"][0][0], "collected")
        pid = re.search(r"pid=(\d+)", got["k3-rpm"][0][1]).group(1)
        self.assertIn("LEFT RUNNING: %s k3-rpm" % pid, done.out)
        self.assertEqual(tree["raw/k3-rpm.partial"], b"part\n")
        # the package tool was never killed; nothing else of the run is left
        left = b.sh("for p in /proc/[0-9]*; do tr '\\0' ' ' 2>/dev/null < $p/cmdline; echo; done | grep -v '^$' | grep '/usr/bin/\\|/bin/sleep [0-9]\\{1,3\\} *$\\|lha-collect' | grep -v 'tr \\|grep\\|sleep 3000\\|sleep [0-9] *$\\|sleep 1[0-5] *$' || true")
        self.assertIn("/usr/bin/rpm", left)
        self.assertEqual(len(left.strip().split("\n")), 1, left)
        self.intact(b, tree)

    def test_deadlines_with_fifo(self):
        """AC-R06: a program that ends at TERM, one that ignores it, a package tool that must not be killed."""
        self.deadlines(False)

    def test_deadlines_with_sleep(self):
        """AC-R06: the same under the other timer."""
        self.deadlines(True)

    def test_interrupt(self):
        """AC-R08: one Ctrl-C ends the step at hand, leaves the rest out and packs the folder."""
        b = self.box()
        self.tool(b, "ip", self.HANG)
        self.full(b, [step("k1-neigh", "ip", obj="neigh"), step("k2-rule", "ip", obj="rule"), step("k3-hosts", "fs-stat", path="/etc/hosts")],
                  grant=["C5", "C7", "C8"])
        run = self.start(b, "s1")
        self.begun(b, "k1-neigh")
        time.sleep(0.5)
        began = time.time()
        b.sh("kill -INT -- -" + self.group(b))
        done = run.result()
        self.assertLess(time.time() - began, 12 * SLOW)
        self.assertEqual(done.code, 0, done.out[-1500:])
        tree = b.bundle()
        got = steps(tree)
        self.assertEqual(got["k1-neigh"][0][0], "open")
        for ident in ("k2-rule", "k3-hosts"):
            self.assertEqual(got[ident][0][0], "skipped (interrupt)")
        self.assertEqual(got["epi-clock"][0][0], "collected")
        self.assertIn(b"run=interrupted", tree["RUNINFO.txt"])
        self.intact(b, tree)

    def test_hangup_and_closed_screen(self):
        """AC-R21: a dropped session and a closed pipe do not end the run."""
        b = self.box()
        self.tool(b, "ip", 'case "$*" in *neigh*) n=$SECONDS; while [ $((SECONDS - n)) -lt 4 ]; do :; done; echo done ;; esac')
        self.full(b, [step("k1-neigh", "ip", obj="neigh"), step("k2-rule", "ip", obj="rule")])
        run = self.start(b, "s1")
        self.begun(b, "k1-neigh")
        b.sh("kill -HUP -- -" + self.group(b))
        run.result()
        self.wait_for(b, "ls %s/out/*.tar* >/dev/null 2>&1; [ -z \"$(%s)\" ]" % (WORK, self.RUNNERS))
        tree = b.bundle()
        self.assertEqual(steps(tree)["k1-neigh"][0][0], "collected", steps(tree)["k1-neigh"])
        self.assertEqual(steps(tree)["epi-clock"][0][0], "collected")
        b.package("s2", "probe")
        b.sh(" ".join("'%s'" % w for w in b.line("s2", out="o2")) + " | head -1; true")
        self.wait_for(b, "ls %s/o2/*.tar* >/dev/null 2>&1" % WORK)
        text = b.sh("cat %s/o2/*.summary" % WORK)
        for start in ("GATE hostname", "HOSTCLOCK", "END BY:", "MANIFEST0 ", "MANIFEST "):
            self.assertIn("\n" + start, "\n" + text)

    def test_killed_runner_then_pack(self):
        """AC-R03: after an untrappable signal the watcher still ends the child; pack waits for it and then packs."""
        b = self.box()
        self.tool(b, "ip", self.HANG)
        self.full(b, [step("k1-addr", "ip", obj="addr")], kit_files=table(ip=8 if SLOW == 1 else 14))
        run = self.start(b, "s1")
        self.begun(b, "k1-addr")
        self.wait_for(b, "grep -q addr %s/out/b*/raw/k1-addr.cmd" % WORK)
        time.sleep(1)
        b.sh("p=$(%s); for q in $p; do r=$(cat /proc/$q/stat); set -- ${r##*) }; case \" $p \" in (*\" $2 \"*) ;; (*) kill -KILL $q; esac; done"
             % self.RUNNERS.replace("echo ${p#/proc/}", "echo ${p#/proc/} | tr '\\n' ' '"))
        run.result()
        early = b.pack(folder="s1")
        self.assertRegex(early.out, r"FAILED: pack child pid=\d+ step=k1-addr wait=\d+ s")
        self.wait_for(b, "! grep -aq '[a]ddr' /proc/[0-9]*/cmdline 2>/dev/null", 40)
        done = b.pack(folder="s1")
        self.assertEqual(done.code, 0, done.out)
        self.assertIn("INCOMPLETE: no MANIFEST0.sha256", done.out)
        tree = b.bundle()
        self.assertEqual(steps(tree)["k1-addr"][0][0], "open")
        self.intact(b, tree)


class Budgets(Case):
    def test_caps_and_budgets(self):
        """AC-R04 (a, its file part): an endless output stops at the cap; starts and seconds that run out leave steps out."""
        b = self.box()
        self.tool(b, "ip", 'case "$*" in *rule*) echo one ;; *) while :; do echo 0123456789012345678901234567890123456789; done ;; esac')
        lines = [step("k1-addr", "ip", obj="addr"), step("k2-rule", "ip", obj="rule")]
        self.full(b, lines + [step("k%d-rule" % n, "ip", obj="rule") for n in range(3, 60)], max_starts=90)
        done = b.run("s1")
        self.assertEqual(done.code, 0, done.out[-1500:])
        tree = b.bundle()
        got = steps(tree)
        self.assertEqual(len(tree["raw/k1-addr.out"]), 256 * 1024)
        self.assertLessEqual(len(tree["raw/k1-addr.err"]), 256 * 1024)
        self.assertEqual(got["k2-rule"][0][0], "collected")
        self.assertEqual(got["k59-rule"][0][0], "skipped (budget)")
        self.assertEqual(got["epi-clock"][0][0], "collected")
        self.assertEqual(got["run-manifest0"][0][0], "collected")
        info = dict(ln.split("=", 1) for ln in tree["RUNINFO.txt"].decode("latin-1").split("\n") if re.match(r"starts=|out-kib=", ln))
        self.assertLessEqual(int(info["starts"]), 90)
        self.assertEqual(b.sh("ls -A / /root %s/s1 | grep '^core$\\|^core[.][0-9]' || true" % WORK), "")

    def test_wall_clock(self):
        """The wall clock ends a step before its deadline, the rest is left out, the end of the run still runs."""
        b = self.box()
        self.tool(b, "ip", Signals.HANG)
        self.full(b, [step("k1-neigh", "ip", obj="neigh"), step("k2-rpm", "ip", obj="addr"), step("k3-rule", "ip", obj="rule")],
                  max_wall=34 if SLOW == 1 else 44, max_load_wait=0)
        began = time.time()
        done = b.run("s1")
        self.assertLess(time.time() - began, 34 + 30 * SLOW)
        got = steps(b.bundle())
        self.assertEqual(got["k1-neigh"][0][0], "timeout")
        self.assertEqual(got["k3-rule"][0][0], "skipped (budget)")
        self.assertEqual(got["epi-clock"][0][0], "collected", done.out[-500:])


class Confinement(Case):
    def test_places(self):
        """Links, FIFOs, devices, sparse files, hostile names, a private key: never followed, never a hang, never copied."""
        b = self.box()
        mark, key = "canary-" + os.urandom(6).hex(), "-----BEGIN RSA PRIVATE " + "KEY-----"
        self.assertEqual(b.sh("mkdir -p /etc/cron.d /srv/far; cd /etc/cron.d; rm -f *; echo %s > /root/secret; ln -s /root/secret link; mkfifo fifo; "
                              "mknod dev c 1 5; dd if=/dev/zero of=sparse bs=1 count=1 seek=4294967296 2>/dev/null; echo plain > plain; "
                              "echo %s > $'new\\nline'; echo esc > $'e\\033[31m'; echo '%s' > key; ln -s /srv/far /etc/cron.hourly2; echo -n; : > empty"
                              % (mark, "hostile-name", key)), "")
        names = ("link", "fifo", "dev", "sparse", "plain", "key", "empty", "absent")
        self.full(b, [step("k-%s" % n, "rd-persist", "B-46", "c8", path="/etc/cron.d/" + n, cap=64) for n in names]
                  + [step("k-set", "rd-persist", "B-46", set="p-cron", cap=64), step("k-hash", "fs-hash", "B-46", "c8", path="/etc/cron.d/plain"),
                     step("k-hashlink", "fs-hash", "B-46", "c8", path="/etc/cron.d/link")],
                  grant=["C5", "C7", "C8"])
        done = b.run("s1")
        self.assertEqual(done.code, 0, done.out[-1500:])
        tree = b.bundle()
        got = {k: v[0][0] for k, v in steps(tree).items() if 0 in v}
        want = {"k-link": "refused (link)", "k-fifo": "refused (validation)", "k-dev": "refused (validation)", "k-plain": "collected",
                "k-key": "refused (data-class)", "k-absent": "absent", "k-sparse": "refused (size)", "k-hashlink": "refused (link)"}
        self.assertEqual({k: got.get(k) for k in want}, want)
        everything = b"\n".join(tree.values()) + done.out.encode()
        self.assertNotIn(mark.encode(), everything)
        self.assertNotIn(key.encode(), everything)
        self.assertNotIn(b"\x1b[31m", tree["FILES.tsv"] + tree["STEPS.tsv"] + tree["RUNINFO.txt"] + done.out.encode())
        self.assertIn(b"plain", tree["raw/k-set.out"])
        rows = members(tree, "k-set")
        self.assertEqual(rows["/etc/cron.d/link"], "refused (link)")
        info = tree["RUNINFO.txt"].decode("latin-1").lower()
        self.assertIn("name-dropped=k-set /etc/cron.d/new\\x0aline", info)       # never an operand, but on record
        self.assertIn("name-dropped=k-set /etc/cron.d/e\\x1b[31m", info)
        self.intact(b, tree)

    def race(self, b, swap):
        mark = "canary-" + os.urandom(6).hex()
        b.sh("printf 'u1:x:1001:1001::/home/u1:/bin/bash\\n' >> /etc/passwd; echo %s > /root/secret; chmod 600 /root/secret; mkdir -p /home/u1/.ssh; "
             "echo own-line > /home/u1/.ssh/authorized_keys; chmod 755 /home /home/u1; mkdir -p /srv/far; echo %s > /srv/far/authorized_keys; "
             "chmod 755 /srv/far; chmod 600 /srv/far/authorized_keys; chown -R 1001 /home/u1" % (mark, mark))
        swap = swap.replace("done", "n=$((n + 1)); echo $n > /tmp/count; done")
        subprocess.run(["docker", "exec", "-d", "-u", "1001", b.name, "/bin/bash", "-c", swap], check=True)
        self.full(b, [step("k%d-keys" % n, "rd-trust", "B-41", "c8", path="/home/u1/.ssh/authorized_keys", cap=64) for n in range(1, 25)]
                  + [step("h%d-keys" % n, "fs-hash", "B-41", "c8", path="/home/u1/.ssh/authorized_keys") for n in range(1, 10)],
                  grant=["C5", "C7", "C8"])
        done = b.run("s1")
        self.assertEqual(done.code, 0, done.out[-1500:])
        tree = b.bundle()
        self.assertNotIn(mark.encode(), b"\n".join(tree.values()))
        digest = hashlib.sha256((mark + "\n").encode()).hexdigest()
        self.assertNotIn(digest.encode(), b"\n".join(d for n, d in tree.items() if n.startswith("raw/")))
        got = [v[max(v)][0] for k, v in steps(tree).items() if k.endswith("-keys")]
        self.assertTrue(set(got) <= {"collected", "refused (link)", "refused (chain)", "refused (identity)", "refused (validation)", "absent",
                                     "skipped (budget)", "failed", "empty"}, got)
        count = int(b.sh("cat /tmp/count"))
        self.assertGreater(count, 30, "the other side of the race did not run")
        print("%-14s race: %d swaps, %s" % (IMAGE, count, dict(collections.Counter(got))), flush=True)
        self.intact(b, tree)

    def test_race_on_the_file(self):
        """AC-R01: the file is exchanged with a link to a file of root while it is read, over and over."""
        self.race(self.box(), "cd /home/u1/.ssh; echo own-line > a; ln -s /root/secret l; while :; do cp -P l t; mv -T t authorized_keys; cp a t; "
                              "mv -T t authorized_keys; done")

    def test_race_on_the_folder(self):
        """AC-R02: the folder is exchanged with a link to another one, over and over."""
        self.race(self.box(), "cd /home/u1; while :; do mv -T .ssh real; ln -s /srv/far .ssh; rm .ssh; mv -T real .ssh; done")


class Headroom(Case):
    IDLE = "0.10 0.10 0.10 1/100 1\n"

    def loaded(self, load, memory=None):
        folder = tempfile.mkdtemp(prefix="lha-test-")
        self.addCleanup(subprocess.run, ["rm", "-rf", folder])
        options = []
        for name, text in (("loadavg", load), ("meminfo", memory)):
            if text is None:
                continue
            path = os.path.join(folder, name)
            with open(path, "w") as fh:
                fh.write(text)
            options += ["-v", "%s:/proc/%s" % (path, name)]
        b = self.box(*options)
        b.sh("echo x > /etc/sudoers")
        return b, os.path.join(folder, "loadavg")

    HELD = [step("k1-hash", "fs-hash", "B-40", set="c-authz"), step("k2-rule", "fs-stat", set="c-authz")]

    def test_busy_host(self):
        """AC-R27, AC-R29, AC-R34 (a, c): a host that stays busy: a wait, then the held step is left out; a floor of the owner refuses."""
        b, _ = self.loaded("900.00 900.00 900.00 1/100 1\n")
        self.full(b, self.HELD, max_load_wait=12)
        done = b.run("s1")
        self.assertEqual(done.code, 0, done.out[-1500:])
        self.assertRegex(done.line("GATE load "), r"load1=900\.00 .*over=load")
        self.assertIn("WAIT load before=k1-hash up to 3 s", done.out)
        got = steps(b.bundle())
        self.assertEqual(got["k1-hash"][0][0], "skipped (load)", got["k1-hash"])
        self.assertEqual(got["epi-clock"][0][0], "collected")
        self.assertRegex(done.out, r"skipped \(load\): 2")
        b.package("floor", "full", steps=self.HELD, stop_load_pct=2000)
        self.assertRegex(b.run("floor", out="o2").out, r"FAILED: host-busy load1=900\.00")
        self.assertEqual(b.sh("ls -d %s/o2 2>/dev/null || true" % WORK), "")

    def test_load_that_falls(self):
        """AC-R30: the load falls during the wait; the step then runs."""
        b, path = self.loaded("900.00 900.00 900.00 1/100 1\n")
        self.full(b, self.HELD, max_load_wait=120)
        run = self.start(b, "s1")
        self.wait_for(b, "grep -q '^WAIT load' %s/out/*.summary 2>/dev/null" % WORK)
        with open(path, "r+") as fh:
            fh.write("0.10 0.10 0.10 1/100 1     \n")
            fh.truncate()
        done = run.result()
        tree = b.bundle()
        self.assertEqual(steps(tree)["k1-hash"][0][0], "collected", done.out[-800:])
        self.assertRegex(tree["RUNINFO.txt"].decode("latin-1"), r"load-wait before=k1-hash seconds=\d+ load1=900\.00")

    def test_memory(self):
        """AC-R33 (c), AC-R27 (no MemAvailable): little memory left holds a step; without the figure the sum of others stands in."""
        short = "MemTotal: 4194304 kB\nMemFree: 104800 kB\nMemAvailable: 204800 kB\nBuffers: 0 kB\nCached: 100000 kB\n"
        b, _ = self.loaded(self.IDLE, short)
        self.full(b, self.HELD, max_load_wait=0)
        done = b.run("s1")
        self.assertIn("over=mem", done.line("GATE load "))
        self.assertEqual(steps(b.bundle())["k1-hash"][0][0], "skipped (load)")
        old = "MemTotal: 4194304 kB\nMemFree: 2104800 kB\nBuffers: 0 kB\nCached: 1000 kB\nShmem: 0 kB\nSReclaimable: 0 kB\n"
        b, _ = self.loaded(self.IDLE, old)
        self.full(b, self.HELD, max_load_wait=0)
        self.assertIn("over=none", b.run("s1").line("GATE load "))
        self.assertEqual(steps(b.bundle())["k1-hash"][0][0], "collected")


class Logs(Case):
    def test_preservation(self):
        """AC-R28, AC-R35: rotated logs are kept whole under max-log-kib, what is left out is named, the priority is lowered for it."""
        b = self.box()
        self.needs_find(b)
        b.sh("cd /var/log; rm -f messages* secure*; for n in 1 2 3; do head -c 900000 /dev/urandom > messages-2026010$n; done; echo now > messages; "
             "echo s1 > secure-20260101; echo s > secure; head -c 90000 /dev/urandom | gzip > cron-20260101.gz; echo c > cron")
        b.package("s0", "probe", max_log_kib=2048)
        done = b.run()
        self.assertEqual(done.code, 0, done.out[-1500:])
        tree = b.bundle()
        logs = {n: d for n, d in tree.items() if n.startswith("logs/")}
        self.assertTrue(logs, steps(tree))
        self.assertRegex(done.out, r"LOG LEFT OUT: log=/var/log/messages files=\d+ kib=\d+ cause=over-max-log-kib")
        kept = [r for ident in steps(tree) if ident.startswith("keep-") for r in members(tree, ident)]
        self.assertTrue(any("secure" in k for k in kept), kept)
        self.assertRegex(tree["RUNINFO.txt"].decode("latin-1"), r"priority cpu=\S+ io=\S+ nice-back=")
        self.intact(b, tree)


class Sizes(Case):
    def test_every_log_is_kept_and_counted(self):
        """No log group takes the room of the next one, and the size on record is the size of the file."""
        b = self.box()
        self.needs_find(b)
        b.sh("cd /var/log; rm -rf *; for g in messages secure cron maillog; do echo $g > $g; echo old-$g > $g.1; done; head -c 60000 /dev/urandom | gzip > boot.log-20260101.gz; echo b > boot.log")
        b.package("s0", "probe")
        done = b.run()
        self.assertEqual(done.code, 0, done.out[-1500:])
        self.assertNotIn("LOG LEFT OUT", done.out)
        tree = b.bundle()
        states = [p[0] for p in steps(tree)["keep-logs"].values()]
        self.assertGreater(len(states), 3)
        self.assertEqual(set(states), {"collected"})
        sizes = {int(c[0]) for (ident, _p), c in supplements(tree).items() if ident == "keep-logs" and c[0] != "-"}
        real = {len(d) for n, d in tree.items() if n.startswith("logs/keep-logs-")}
        self.assertEqual(sizes, real)
        total = sum(len(d) for n, d in tree.items()) // 1024
        self.assertLess(int(re.search(r"(?m)^out-kib=(\d+)", tree["RUNINFO.txt"].decode("latin-1")).group(1)), total + 4096)
        self.intact(b, tree)


class Gap(Case):
    def test_gap_run(self):
        """A later run: names changed since a time, through a reference file below the output folder."""
        b = self.box()
        self.needs_find(b)
        b.sh("echo old > /srv/old; touch -t 202001010000 /srv/old; echo new > /srv/new")
        b.package("s2", "gap", steps=[step("k1-since", "fs-walk", "B-36", "c8", path="/srv", sel="since", since=box.stamp(-1)[:11] + "00:00:00Z"),
                                      step("k2-since", "fs-walk", "B-36", "c8", path="/etc", sel="since", since=box.stamp(0)[:11] + "00:00:00Z")],
                  grant=["C5", "C7", "C8"])
        before = b.sh(LISTING)
        done = b.run("s2")
        self.assertEqual(done.code, 0, done.out[-1500:])
        self.assertEqual(b.sh(LISTING), before)
        tree = b.bundle()
        self.assertIn(b" /srv/new\0", tree["raw/k1-since.out"])
        self.assertIn(steps(tree)["k1-since"][0][0], ("collected",))


# ------------------------------------------------------------ several tests at a time, several images

def one_image(names) -> int:
    loader = unittest.TestLoader()
    classes = [c for c in globals().values() if isinstance(c, type) and issubclass(c, Case) and c is not Case]
    tests = [t for c in classes for t in loader.loadTestsFromTestCase(c)]
    tests = [t for t in tests if not names or any(n in t.id() for n in names)]
    bad, lock = [], threading.Lock()

    def run(test):
        result, began = unittest.TestResult(), time.time()
        test.run(result)
        word = "failed" if result.failures or result.errors else "left out" if result.skipped else "ran"
        with lock:
            print("%-14s %-60s %-8s %4d s" % (IMAGE, test.id().split(".", 1)[1], word, time.time() - began), flush=True)
            for _, text in result.failures + result.errors:
                bad.append(test)
                print(text, flush=True)

    with concurrent.futures.ThreadPoolExecutor(int(os.environ.get("LHA_JOBS", "8"))) as pool:
        list(pool.map(run, tests))
    b = Box(IMAGE)
    version = b.sh("echo $BASH_VERSION").strip()
    b.close()
    print("RESULT %s bash=%s tests=%d failed=%d" % (IMAGE, version, len(tests), len(bad)), flush=True)
    return 1 if bad or not tests else 0


def all_images(names) -> int:
    def run(image):
        env = dict(os.environ, LHA_IMAGE=image, LHA_JOBS="4")
        done = subprocess.run([sys.executable, "-B", os.path.realpath(__file__)] + names, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        print(done.stdout.decode("utf-8", "replace"), flush=True)
        return done.returncode, re.findall(r"^RESULT .*", done.stdout.decode("utf-8", "replace"), re.M)

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = list(pool.map(run, box.IMAGES))
    print("\n".join(ln for _, lines in results for ln in lines))
    return 1 if any(code for code, _ in results) else 0


if __name__ == "__main__":
    words = sys.argv[1:]
    if "--image" in words:
        at = words.index("--image")
        os.environ["LHA_IMAGE"] = IMAGE = words[at + 1]
        SLOW = 4 if IMAGE in box.OLD else 1
        del words[at:at + 2]
    if "--full" in words:
        words.remove("--full")
        sys.exit(all_images(words))
    sys.exit(one_image(words))
