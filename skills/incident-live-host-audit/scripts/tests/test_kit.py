#!/usr/bin/env python3
"""The kit: its tables, classes and counts, the check against the release, and the linter with one bad kit per rule."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)

import lint_kit                             # noqa: E402
from lha import core, grammar, kit          # noqa: E402

KIT = kit.load()


def changed(**files) -> kit.Kit:
    """The shipped kit with other bytes for some files: templates, sets, never, probe, quick, runner; None takes one away."""
    names = {"templates": "templates.tsv", "sets": "sets.tsv", "never": "never-run.tsv", "probe": "specs/probe.spec", "quick": "specs/quick.spec",
             "runner": kit.RUNNER_FILE}
    data = dict(KIT.data)
    for key, value in files.items():
        if value is None:
            data.pop(names[key], None)
        else:
            data[names[key]] = value
    return kit.Kit("", data)


def with_cell(table: str, row: str, column: str, value: str) -> bytes:
    """A table with one cell changed."""
    lines = KIT.data[table].decode().split("\n")
    head = lines[0].split("\t")
    key = {"templates.tsv": "id", "sets.tsv": "set", "never-run.tsv": "id"}[table]
    for n, ln in enumerate(lines):
        cells = ln.split("\t")
        if n and cells[head.index(key)] == row:
            cells[head.index(column)] = value
            lines[n] = "\t".join(cells)
            return "\n".join(lines).encode()
    raise KeyError(row)


def rules(k) -> set:
    return {f.rule for f in lint_kit.lint(k)}


class Tables(unittest.TestCase):
    def test_the_counts_of_the_annex(self):
        self.assertEqual([t.order for t in KIT.templates.values() if t.kind == "template"], list(range(1, 48)))
        self.assertEqual([t.id for t in KIT.templates.values() if t.kind == "builtin"], ["s0-proc", "s0-sock", "p-env"])
        self.assertEqual(sum(t.in_spec for t in KIT.templates.values()), 38)
        self.assertEqual((len(KIT.sets), len(KIT.never_run)), (66, 55))
        self.assertEqual(len({p for t in KIT.templates.values() for p in t.programs()}), 38)
        self.assertEqual(len(KIT.sets["s-never"].members), 35)      # 27 paths, 7 names in every home, 1 exclusion
        self.assertEqual([r["id"] for r in KIT.never_run if r["kind"] == "review"], ["3", "6", "7", "35", "53"])

    def test_a_cell_that_depends_on_a_parameter(self):
        """The default first, exceptions behind it; key= fits any value."""
        t = KIT.templates
        self.assertEqual([t["fs-hash"].value("deadline", {"set": s}) for s in ("s-bin", "p-all")], ["300", "60"])
        self.assertEqual([t["rd-history"].value("needs", p) for p in ({"set": "h-admin"}, {"set": "h-all"}, {"account": "root"})], ["none", "c10", "c8"])
        self.assertEqual(t["fs-walk"].value("stages", {"sel": "suid"}), "G")
        self.assertEqual(t["ipt-save"].words({"table": "nat"}), ["-c", "-t", "{table}"])
        self.assertEqual(t["ps-links"].words({"view": "fds"})[-4:], ["/proc/[0-9]*/fd/*", "-printf", "%m %p\\0%l\\0", ")"])

    def test_every_directive_pattern_fits_its_lines_and_no_comment(self):
        """One line that matches, one commented-out line that does not, through the tool that runs on the host."""
        lines = {"auditd": "max_log_file_action = ROTATE", "sshd": "  PermitRootLogin no", "journald": "Storage=persistent",
                 "rsyslog-fwd": '*.* action(type="omfwd" target="192.0.2.1")', "logrotate": "/var/log/app.log {", "login": "PASS_MAX_DAYS\t90",
                 "resolver": "passwd:  files", "httpd": '<Directory "/srv/app">', "nginx": "server_name web01.example.test;"}
        more = {"rsyslog-fwd": "*.* @192.0.2.1", "logrotate": "weekly", "sshd": "match user svc-app"}
        self.assertEqual(sorted(lines), sorted(next(p for p in KIT.templates["cfg-get"].params if p.name == "dset").values))
        for name, line in list(lines.items()) + list(more.items()):
            words = KIT.templates["cfg-get"].words({"dset": name})
            for text, want in ((line, 0), ("# " + line, 1), ("  #" + line, 1)):
                got = subprocess.run(["grep"] + words[:7], input=(text + "\n").encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.assertEqual(got.returncode, want, (name, text, got.stderr))
        words = KIT.templates["cfg-get"].words({"dset": "sshd"})
        self.assertEqual(subprocess.run(["grep"] + words[:7], input=b"PortForwarding no\n", stdout=subprocess.PIPE).returncode, 1)

    def test_the_never_run_patterns(self):
        """A form that must not appear matches its row; the forms the kit uses match none."""
        bad = {"1": "docker ps", "4": "ipset list", "11": "ps -e -o pid,user", "12": "netstat -l -t", "15": "dmesg -C", "22": "iptables -t nat -L -n",
               "24": "ss -K", "26": "auditctl -f 2", "27": "journalctl --vacuum-size=1G", "31": "systemctl list-unit-files", "33": "find /tmp -exec x",
               "40": "rpm -Va", "50": "head -c 5 -- /etc/x", "51": "awk -f x.awk", "34": "timeout 5 x", "20": "su - app", "10": "yum history"}
        patterns = {number: rx for number, _, rx in lint_kit.never_patterns(KIT)}
        for number, call in bad.items():
            self.assertTrue(patterns[number].search(call), (number, call))
        for good in ("systemctl list-units --all --no-pager --no-legend", "chronyc -n sources", "head -n 1 -v -- /etc/x", "ss -n -l -t -u -p", "ls -ln /x"):
            self.assertEqual([n for n, rx in patterns.items() if rx.search(good)], [], good)


class Classes(unittest.TestCase):
    def test_the_class_is_a_function_of_template_and_path(self):
        """Main 6.8: a log template does not make a log of the file it is pointed at."""
        cases = (("cp-log", "/var/log/secure", "log"), ("cp-log", "/var/logs", ""), ("cp-log", "/srv/app/conf/secrets.yml", ""), ("log-edge", "/var/log/httpd/a", "log"),
                 ("rd-persist", "/etc/crontab", "persistence"), ("rd-persist", "/etc/cron.d/x", ""), ("rd-trust", "/etc/hosts.equiv", ""),
                 ("rd-trust", "/etc/ssh/ssh_known_hosts", "trust"), ("rd-config", "/srv/app/x", "config(C10)"), ("cp-inert", "/tmp/x", "suspect-file"),
                 ("fs-stat", "/srv/app/x", "general"), ("cfg-get", "/etc/ssh/sshd_config", "config"), ("cfg-get", "/etc/passwd.old", ""), ("cp-log", None, "log"))
        for template, path, want in cases:
            self.assertEqual(KIT.data_class(template, path), want, (template, path))
        facts = [("log-location", "/srv/app/logs"), ("job-definition", "/home/svc-app/job.service")]
        self.assertEqual(KIT.data_class("z-log", "/srv/app/logs/access.log", facts), "log")
        self.assertEqual(KIT.data_class("z-log", "/srv/app/logs2/access.log", facts), "")
        self.assertEqual(KIT.data_class("rd-trust", "/home/svc-app/job.service", facts), "")
        self.assertEqual(KIT.data_class("rd-persist", "/home/svc-app/job.service", facts), "persistence")
        self.assertEqual(KIT.data_class("rd-persist", "/home/svc-app/job.service/x", facts), "")
        self.assertEqual(KIT.data_class("cp-log", "/etc/x.log", [("log-location", "/etc")]), "")     # outside the allowed roots

    def test_a_member_is_literal(self):
        """A value that only matches a pattern of a set is no member of it."""
        self.assertTrue(KIT.is_member("/var/tmp"))
        for path in ("/etc/cron.d/backup", "/etc/cron.d/*", "/var/tmp/", "/root/.ssh"):
            self.assertFalse(KIT.is_member(path), path)

    def test_roots(self):
        for template, path, want in (("fs-stat", "/proc/1/maps", False), ("fs-stat", "/process", True), ("fs-list", "/dev/shm/x", True), ("fs-list", "/dev/sda", False),
                                     ("cp-log", "/var/logs", False), ("cp-log", "/var/log", True), ("fs-walk", "/", True)):
            self.assertEqual(KIT.in_roots(template, path), want, path)


class Counts(unittest.TestCase):
    def test_the_probe(self):
        """The parts that the annex counts by hand: 89 programs, 3 priority starts, 64 copies beside those of the job tables; the ceilings hold."""
        spec = KIT.shipped("probe")
        self.assertEqual((len(spec.steps), len(KIT.data["specs/probe.spec"])), (49, 3717))
        got = KIT.starts(spec, "probe")
        copies = sum(KIT.sets[s].copies["P"] for s in ("p-all", "t-homes-auth", "x-volfiles", "h-admin", "p-homes-units"))
        self.assertEqual((got["copies"], copies), (72, 72))
        programs = got["fixed"] + got["steps"] - copies - kit.PRIORITY_STARTS - len(kit.LIST_RAW_BEFORE["probe"])
        self.assertEqual(programs, 89 + 1)            # the annex counts the one of px-hash with the deleted programs
        self.assertEqual(got["expected"], got["fixed"] + got["steps"] + got["stat"] + got["space"])
        most = KIT.starts(spec, "probe", delcopy=True, earlier=True, max_load_wait=300)
        self.assertLessEqual(most["max_starts"], grammar.CEILINGS["probe"]["max-starts"])
        self.assertLessEqual(most["max_timer_starts"], grammar.CEILINGS["probe"]["max-timer-starts"])

    def test_the_prelude_and_a_gap(self):
        """22 prelude steps with 12 metadata starts, and 7 more around the five steps of the worked example."""
        text = (b"lha-spec/1\tstage=s2-1\tsteps=5\nstep\tid=k1\ttemplate=rd-trust\tserves=T-007\tneeds=none\tset=t-homes-auth\tcap=64\n"
                b"step\tid=k2\ttemplate=fs-list\tserves=T-007\tneeds=none\tset=t-homes-ssh\tdepth=1\n"
                b"step\tid=k3\ttemplate=cfg-get\tserves=T-007\tneeds=none\tset=c-sshd\tdset=sshd\n"
                b"step\tid=k4\ttemplate=fs-stat\tserves=T-007\tneeds=none\tset=c-sshd\nstep\tid=k5\ttemplate=pw-age\tserves=T-006\tneeds=none\n")
        got = KIT.starts(grammar.parse_spec(text, KIT), "gap", earlier=True)
        self.assertEqual(got["stat"], 19)
        self.assertEqual(got["fixed"] + got["steps"] - got["copies"], 9 + 3 + 22 + 5 + 5 + 1 + 1 + 2)
        self.assertEqual(got["max_starts"], -(-got["expected"] * 5 // 4))
        self.assertEqual(KIT.read_kib(grammar.parse_spec(text, KIT), "gap"), grammar.CEILINGS["gap"]["max-read-kib"])

    def test_the_order_of_a_run(self):
        ids = [s.id for s in KIT.order(KIT.shipped("probe"), "probe", delcopy=True, earlier=True)]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids) - {s.id for s in KIT.shipped("probe").steps}, set(kit.FIXED_STEPS))
        for first, later in (("pre-clock", "p-dmesg"), ("p-dmesg", "pre-sock-listen"), ("p-links", "pre-socks"), ("pre-socks", "p-fds"), ("p-fds", "p-ps-args"),
                             ("p-delexe", "p-delcopy"), ("pre-keys-hash", "p-persist"), ("x-bpf", "keep-ju"), ("keep-derived", "epi-mods"), ("epi-clock", "e-earlier")):
            self.assertLess(ids.index(first), ids.index(later), (first, later))
        quick = [s.id for s in KIT.order(KIT.shipped("quick"), "quick")]
        self.assertLess(quick.index("pre-netstat-l"), quick.index("q-sock-all"))


class Release(unittest.TestCase):
    """AC-S01, the check that package.py makes before anything else."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = os.path.join(temp.name, "kit")
        shutil.copytree(kit.KIT_DIR, self.path)
        os.chmod(self.path, 0o700)
        self.want = lint_kit.write_sums(self.path)

    def refused(self, want=None):
        with self.assertRaises(core.Refused) as caught:
            kit.load(self.path).check_files(want or self.want)
        return str(caught.exception)

    def test_the_kit_as_it_was_listed(self):
        self.assertEqual(kit.load(self.path).check_files(self.want), self.want)
        with open(os.path.join(self.path, "SHA256SUMS"), "rb") as fh:
            data = fh.read()
        self.assertEqual(hashlib.sha256(data).hexdigest(), self.want)
        tool = shutil.which("shasum") or shutil.which("sha256sum")
        if tool:                                     # the operator's own checking form reads the list
            args = [tool, "-a", "256"] if tool.endswith("shasum") else [tool]
            got = subprocess.run(args + ["-c", "SHA256SUMS"], cwd=self.path, stdout=subprocess.PIPE, universal_newlines=True)
            self.assertEqual((got.returncode, got.stdout.count(": OK\n")), (0, data.count(b"\n")))

    def test_a_difference_names_the_file(self):
        """AC-S01: a changed, an added and a missing file, a changed list, and the hash of another release."""
        with open(os.path.join(self.path, "sets.tsv"), "ab") as fh:
            fh.write(b"\n")
        with self.assertRaises(core.Refused):
            kit.load(self.path)                      # not even readable as a table
        shutil.copyfile(os.path.join(kit.KIT_DIR, "sets.tsv"), os.path.join(self.path, "sets.tsv"))
        with open(os.path.join(self.path, "never-run.tsv"), "w", encoding="ascii") as fh:
            fh.write(KIT.data["never-run.tsv"].decode().replace("ufw status", "ufw  status"))
        self.assertIn("never-run.tsv", self.refused())
        lint_kit.write_sums(self.path)
        self.assertIn("SHA256SUMS", self.refused())  # the list fits the files and not the release
        with open(os.path.join(self.path, "extra"), "w", encoding="ascii") as fh:
            fh.write("x")
        self.assertIn("extra", self.refused())
        os.unlink(os.path.join(self.path, "extra"))
        os.unlink(os.path.join(self.path, "specs", "quick.spec"))
        self.assertIn("quick.spec is missing", self.refused())

    def test_a_link_in_the_kit_is_refused(self):
        os.symlink("/etc/hosts", os.path.join(self.path, "specs", "x.spec"))
        with self.assertRaises(core.Refused) as caught:
            kit.load(self.path)
        self.assertIn("specs/x.spec", str(caught.exception))

    def test_no_option_or_variable_selects_a_kit(self):
        """Main 14: a test reaches another kit from Python only."""
        env = dict(os.environ, LHA_KIT=self.path, KIT_DIR=self.path, LHA_KIT_DIR=self.path)
        got = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "lint_kit.py"), "--kit", self.path], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(got.returncode, 2)
        for name in ("lint_kit.py", "spec.py", os.path.join("lha", "kit.py")):
            with open(os.path.join(SCRIPTS, name), encoding="utf-8") as fh:
                self.assertNotIn("os.environ", fh.read(), name)


class TableLint(unittest.TestCase):
    """Main 13 AC-S03: the shipped kit fails no rule, and each bad kit, with one violation, fails its rule."""

    def test_the_shipped_kit(self):
        self.assertEqual(lint_kit.lint(KIT), [])
        got = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "lint_kit.py")], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(got.returncode, 0, got.stdout)
        self.assertEqual(got.stdout.count("not matched by a pattern"), 12)

    def test_one_bad_table_for_each_rule(self):
        row = KIT.templates
        cases = (
            ("K02", "who", "program", "/usr/bin/who"), ("K02", "who", "order", "48"),
            ("K04", "who", "program", "lsof"), ("K04", "auditctl", "pattern", "q=status: -s || q=rules: -D"),
            ("K05", "ps-short", "pattern", "-e -o pid,ppid,user,comm"), ("K05", "ip", "pattern", row["ip"].cell["pattern"].replace("neigh show", "-n neigh show")),
            ("K05", "netstat", "pattern", "view=listen: -l -t || view=all: -n -a"), ("K05", "fs-list", "pattern", row["fs-list"].cell["pattern"].replace("%U %G", "%u %g")),
            ("K17", "rd-access", "pattern", "-c <cap-bytes> -v {T}"), ("K34", "cp-log", "pattern", row["cp-log"].cell["pattern"].replace("iflag=nofollow,nonblock[,noatime]", "iflag=noatime")),
            ("K22", "who", "deadline", "301"), ("K22", "who", "deadline", "soon"), ("K22", "who", "kill", "kill"), ("K22", "who", "cap_kib", "none"),
            ("K22", "pkg-rpm", "cap_kib", "1024"), ("K22", "who", "after_cap", "maybe"), ("K22", "who", "content", "some"), ("K22", "who", "step_class", "mem"),
            ("K22", "nft-list", "gate", "-"), ("K22", "ipt-save", "gate", "backend:legacy"), ("K22", "auditctl", "gate", "proc:auditd"),
            ("K22", "unit-states", "daemon", "-"), ("K22", "unit-states", "gate", "-"), ("K31", "unit-states", "gate", "proc:systemd-journald-x"),
            ("K22", "who", "executes_audited_binary", "yes"), ("K22", "who", "starts_service", "yes"), ("K22", "who", "heavy", "often"),
            ("K22", "i-tar", "starts", "1"), ("K22", "cfg-get", "pattern", row["cfg-get"].cell["pattern"].replace("dset=nginx", "dset=other")),
            ("K22", "fs-list", "params", "target:path,set depth:text"), ("K22", "fs-list", "roots", "-"), ("K22", "who", "serves", "79"),
            ("K22", "fs-list", "cap_kib", "1024 set=nowhere:1"),
            ("K32", "pw-age", "pattern", "-F: - /etc/shadow"), ("K32", "pw-age", "pattern", "-F: '{ system($2) }' /etc/shadow"),
            ("K32", "pw-age", "pattern", "-F: '{ print $1 > \"x\" }' /etc/shadow"), ("K32", "pw-age", "pattern", "-f '{ print $1 }' /etc/shadow"),
            ("K36", "i-renice", "pattern", "form=lower: -5 -p <self> || form=back: <nice> -p <self>"), ("K36", "i-ionice", "pattern", "-c 1 -n 7 -p <self>"),
            ("K36", "who", "program", "renice"),
        )
        for rule, ident, column, value in cases:
            with self.subTest(rule=rule, row=ident, column=column):
                self.assertIn(rule, rules(changed(templates=with_cell("templates.tsv", ident, column, value))))

    def test_a_kit_that_cannot_be_read_is_refused(self):
        for change in ({"templates": None}, {"templates": KIT.data["templates.tsv"].replace(b"\tgate\t", b"\tgates\t", 1)},
                       {"templates": with_cell("templates.tsv", "who", "gate", "")}, {"sets": KIT.data["sets.tsv"] + KIT.data["sets.tsv"].split(b"\n")[1] + b"\n"},
                       {"never": KIT.data["never-run.tsv"].replace(b"docker ps", "d\u00f6cker".encode())}):
            with self.assertRaises(core.Refused):
                changed(**change)

    def test_sets(self):
        for ident, column, value in (("p-cron", "members", "etc/crontab"), ("p-cron", "members", "/etc/crontab /proc/1/environ"), ("p-all", "members", "/etc/crontab"),
                                     ("c-authz", "used_by", "fs-stat rd-config"), ("k-tcp", "used_by", "who"), ("h-all", "scope", "-")):
            self.assertIn("sets", rules(changed(sets=with_cell("sets.tsv", ident, column, value))), (ident, value))

    def test_shipped_specs(self):
        """K23, K40 and AC-S24 (e); the caps between two listings and the ceilings of the stage."""
        probe = KIT.data["specs/probe.spec"]
        last = b"step\tid=x-bpf\ttemplate=fs-list\tserves=B-25\tneeds=none\tset=k-bpf\tdepth=2\n"
        self.assertTrue(probe.endswith(last))
        more = probe.replace(b"steps=49", b"steps=50")
        for rule, data in (("K23", probe[:-1]), ("K23", more + b"step\tid=p-x\ttemplate=fs-stat\tserves=B-32\tneeds=none\tpath=/var/tmp\n"),
                           ("K23", more + b"step\tid=p-x\ttemplate=who\tserves=B-11\tneeds=none\n"),
                           ("K23", more + b"step\tid=p-x\ttemplate=jr-export\tserves=B-66\tneeds=none\tsince=2026-01-01T00:00:00Z\tuntil=2026-01-02T00:00:00Z\n")):
            self.assertEqual(rules(changed(probe=data)), {rule}, data[-120:])
        heavy = b"lha-spec/1\tstage=s2-1\tsteps=1\nstep\tid=f-suid\ttemplate=fs-walk\tserves=B-33\tneeds=none\tpath=/var/tmp\tsel=suid\n"
        self.assertEqual(rules(kit.Kit("", dict(KIT.data, **{"specs/gap.spec": heavy}))), {"K40"})
        self.assertIn("caps", rules(changed(templates=with_cell("templates.tsv", "dmesg", "cap_kib", "8192"))))
        many = b"".join(b"step\tid=q-%d\ttemplate=fs-hash\tserves=B-46\tneeds=none\tset=c-sshd\n" % n for n in range(30))
        quick = KIT.data["specs/quick.spec"]
        count = len(KIT.shipped("quick").steps)
        self.assertEqual(rules(changed(quick=quick.replace(b"steps=%d" % count, b"steps=%d" % (count + 30)) + many.replace(b"B-46", b"B-43"))), {"starts"})

    def test_a_modified_kit_is_not_held_to_the_size(self):
        """AC-S36 (c): the two size counts are reported for a field fix and fail on nothing."""
        lines = KIT.data["templates.tsv"].decode().split("\n")
        extra = lines[21].replace("\twho\t", "\twho2\t", 1).split("\t")
        extra[0] = "48"
        table = ("\n".join(lines[:48] + ["\t".join(extra)] + lines[48:])).encode()
        k = changed(templates=table, runner=None)
        self.assertEqual({f.rule for f in lint_kit.lint(k)}, {"K02"})
        self.assertEqual(lint_kit.lint(k, modified=True), [])
        self.assertEqual(lint_kit.sizes(k)[0], 48)


# One line that breaks one rule. It stands in a function of its own at the end
# of the runner, so it does not depend on what the runner is made of.
BAD_LINES = (
    ("K01", 'frobnicate x'), ("K01", 'exec "$@"'), ("K02", 'say /usr/sbin/frob'), ("K03", '"$cmd" x'), ("K04", 'x=/proc/kcore'),
    ("K07", "trap 'x=1' USR2"), ("K08", 'read -r a | read -r b'), ("K09", 'read -r a <<< "$b"'), ("K10", 'printf "$fmt" > "$OUT/x"'), ("K10", 'echo "$a"'),
    ("K11", 'n_a=$(( b + 1 ))'), ("K11", '[ "$a" -gt 1 ]'), ("K11", 'n_a=$1'), ("K11", 'let a=1'), ("K12", 'set -- a{1,2}'), ("K13", 'eval "$a"'),
    ("K13", 'a=$(up)'), ("K14", 'ulimit -f "$n_size"'), ("K15", 'x=' + "a" * 100), ("K16", 'timeout 5 up'), ("K16", '/bin/sleep 5'), ("K16", 'read -r -t 1 _ <&9'),
    ("K17", 'set -- $a'), ("K18", "printf 'x' > /tmp/x"), ("K19", 'wait'), ("K20", 'kill -TERM "$child"'), ("K21", "say 'this host is clean'"),
    ("K21", "say 'skipped (sleepy)'"), ("K25", "printf 'x\\n'"), ("K25", 'say x || return 1'), ("K26", 'set -u'), ("K27", '[[ "$a" =~ "$re" ]]'),
    ("K28", 'a=$BASHPID'), ("K29", 'case "$a" in 127) return 1 ;; esac'), ("K30", '[ -f "$a" ]'), ("K30", 'read -r a < "$b"'), ("K30", 'set +f'),
    ("K31", 'rest=${line##*) }'), ("K33", ': >| "$OUT/x"'), ("K34", 'cd -P -- "$a"'), ("K34", 'cd /tmp'), ("K38", 'T_find=x'), ("K38", 'find_tool find'),
)


@unittest.skipUnless(kit.RUNNER_FILE in KIT.data, "the kit has no runner yet")
class RunnerLint(unittest.TestCase):
    """AC-S03, AC-S37: each bad runner, with one violation, fails with the id of its rule."""

    def setUp(self):
        self.source = KIT.data[kit.RUNNER_FILE].decode("ascii")

    def rules(self, source, modified=False):
        return {f.rule for f in lint_kit.lint_runner(changed(runner=source.encode("latin-1")), modified)}

    def test_every_name_the_runner_reads_is_set_somewhere(self):
        """ShellCheck is silent about names in capitals, so an unset one would run a tool with an empty argument."""
        code = "\n".join(re.sub(r"(^|\s)#.*$", "", ln) for ln in self.source.split("\n"))
        read = set(re.findall(r"\$\{?#?!?([A-Z][A-Z0-9_]*)\b", code))
        written = set(re.findall(r"\b([A-Z][A-Z0-9_]*)(?:\[[^\n]*?\])?\+?=", code)) | set(re.findall(r"printf -v ([A-Z]\w*)", code))
        for names in re.findall(r"\bread\b([^;|&\n]*)", code):
            written |= set(re.findall(r"\b([A-Z]\w*)", names))
        self.assertEqual({n for n in read - written if n not in ("BASH_VERSION", "SECONDS")}, set())

    def swap(self, old, new):
        self.assertIn(old, self.source)
        return self.rules(self.source.replace(old, new, 1))

    def test_the_shipped_runner(self):
        self.assertEqual(lint_kit.lint_runner(KIT), [])

    def test_one_bad_line_for_each_rule(self):
        for rule, line in BAD_LINES:
            with self.subTest(rule=rule, line=line):
                self.assertIn(rule, self.rules("%slint_probe() {\n  %s\n}\n" % (self.source, line)))

    def test_the_wrapper(self):
        for rule, old, new in (("K24", "trap '' XFSZ; ", ""), ("K24", "ulimit -c 0", "up"), ("K06", 'o="$B/$OUTD/$f$OUTX"', 'o="$HOME/$f"'),
                               ("K35", 'mine "$W" && kill -KILL "$W"', 'kill -KILL "$W"'), ("K20", '[ "$PP" = "$ME" ] || orphan', "[ x = y ] || orphan"),
                               ("K07", "  ( trap '' HUP\n    num", "  ( trap 'exit 1' HUP\n    num"), ("K37", "#@region timer fixed", "#@region timer plain")):
            with self.subTest(rule=rule, old=old):
                self.assertIn(rule, self.swap(old, new))

    def test_the_program_words(self):
        """AC-S37: (a) the program word is no tool variable; (b) one is set outside the lookup (above); (c) a word that is not the row's."""
        self.assertIn("K38", self.swap('15 term-kill "$T_who"', '15 term-kill "$x"'))
        self.assertIn("K39", self.swap('15 term-kill "$T_who" -a', '15 term-kill "$T_who" -b'))
        self.assertIn("K39", self.swap('15 term-kill "$T_who" -a', '60 term-kill "$T_who" -a'))
        self.assertIn("K39", self.swap('15 term-kill "$T_who" -a', '15 term-kill "$T_find" -a'))
        self.assertIn("K02", self.rules(re.sub(r"(?m)^( *)who\)", r"\1whom)", self.source, count=1)))

    def test_the_size(self):
        long = self.source + "# x\n" * (lint_kit.MAX_LINES + 1)
        self.assertIn("K15", self.rules(long))
        self.assertEqual(self.rules(long, modified=True), set())


if __name__ == "__main__":
    unittest.main()
