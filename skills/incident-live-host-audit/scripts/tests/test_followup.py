"""What a returned bundle leads to: anomalies by rule, hits of indicators, and the composed spec of the next visit."""
import json
import os
import re
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import make_bundles as mk                                                    # noqa: E402
from helpers_audit import core                                                # noqa: E402
import facts                                                                 # noqa: E402
import indicators                                                            # noqa: E402
import spec as specs                                                         # noqa: E402
from lha import anomalies, brief_in, bundle as bundles, grammar, kit, parsers                            # noqa: E402
from test_package import Sealed                                              # noqa: E402


class Rules(unittest.TestCase):
    """Each rule over rows made by hand. What is on the authorised list, or in a known-good reference, raises nothing."""

    def setUp(self):
        self.brief = {"authorised": [], "windows": [{"from": "2026-12-01"}]}
        self.keep, brief_in.current = brief_in.current, lambda ws: self.brief
        self.addCleanup(setattr, brief_in, "current", self.keep)

    def allow(self, kind, value, counts=True, host="web-03"):
        self.brief["authorised"].append({"id": "AU-01", "host": host, "kind": kind, "value": value, "counts": counts})

    def rules(self, steps=(), skipped=(), reference=(), offhost=None, read=None, **rows):
        class Bundle:
            steps = read or {}

        class Fake:
            b = Bundle()
            stat_rows = members = staticmethod(lambda *a: [])
        Fake.rows = {t: [dict(r) for r in rows.get(t.replace("-", "_"), [])] for t in facts.TABLES}

        class Ws:
            audit = {"host_label": "web-03", "offhost": offhost or {}}
        record = {"steps": list(steps), "skipped_load": list(skipped), "identity": {"class": "same-instance"}}
        return [(a["rule"], a["object"]) for a in anomalies.run(Ws, Fake, record, frozenset(reference))]

    def test_listeners(self):
        row = {"proto": "tcp6", "port": "8443", "address": "::", "owner": "seen", "program": "x"}
        self.assertEqual(self.rules(listeners=[row, dict(row, proto="tcp")]), [(1, "tcp/8443")])
        self.assertEqual(self.rules(listeners=[dict(row, owner="none-seen")]), [(1, "tcp/8443"), (9, "tcp/8443")])
        self.allow("listener", "TCP/8443")
        self.assertEqual(self.rules(listeners=[row]), [])
        self.assertEqual(self.rules(listeners=[dict(row, proto="packet", inode="77")])[0][0], 9)

    def test_an_entry_that_does_not_count(self):
        row = {"proto": "tcp", "port": "8443", "address": "::", "owner": "seen"}
        self.allow("listener", "tcp/8443", counts=False)
        self.allow("listener", "tcp/8443", host="db-01")
        self.assertEqual(self.rules(listeners=[row]), [(1, "tcp/8443")])

    def test_accounts_and_keys(self):
        account = {"kind": "account", "account": "ann", "login": "yes", "uid": "1001", "admin": "yes", "admin_by": "group wheel"}
        self.assertEqual(self.rules(accounts_keys=[account]), [(1, "account ann"), (3, "rights of ann")])
        self.assertEqual(self.rules(accounts_keys=[dict(account, account="root", uid="0")]), [])
        self.assertEqual(self.rules(accounts_keys=[dict(account, account="toor", uid="0", admin="no")]), [(1, "account toor")])
        key = {"kind": "authorised-key", "key_fp": "SHA256:x", "account": "ann", "file": "/home/ann/.ssh/authorized_keys"}
        self.assertEqual(self.rules(accounts_keys=[key]), [(1, "SHA256:x for ann")])
        self.allow("key", "SHA256:x")
        self.assertEqual(self.rules(accounts_keys=[key]), [])

    def test_changed_in_the_window(self):
        rows = [{"kind": "password-age", "account": "ann", "last_change_day": d} for d in ("2026-11-30", "2026-12-01")]
        self.assertEqual(len(self.rules(accounts_keys=rows)), 1)
        self.brief["windows"] = []
        self.assertEqual(self.rules(accounts_keys=rows), [])

    def test_a_listed_task_whose_file_changed(self):
        """The entry explains the task and not a change of its file while the intruder was there."""
        job = {"kind": "cron", "name": "backup", "file": "/etc/cron.d/backup", "runs": "/a", "account": "root", "category": "B-46", "ctime": "2026-12-05T00:00:00Z"}
        self.assertEqual([r for r, _o in self.rules(persistence=[job])], [1, 2])
        self.allow("task", "backup")
        self.assertEqual(self.rules(persistence=[job]), [(2, "/etc/cron.d/backup")])
        self.assertEqual(self.rules(persistence=[dict(job, ctime="2026-11-05T00:00:00Z")]), [])
        self.assertEqual(self.rules(persistence=[dict(job, sha256="a" * 64)], reference=["a" * 64]), [])

    def test_an_update_is_one_question(self):
        """Many changes without a pause are one anomaly with its members; one that stands apart in time stays alone."""
        packages = [{"name": "p%d" % n, "installed": "2026-12-05T00:%02d:%02dZ" % (n, n)} for n in range(anomalies.LEAST)]
        got = self.rules(packages=packages + [{"name": "late", "installed": "2026-12-05T03:00:00Z"}])
        self.assertEqual(got, [(2, "changes in one go from 2026-12-05T00:00:00Z"), (2, "package late")])
        self.assertEqual(len(self.rules(packages=packages[1:])), anomalies.LEAST - 1)
        slow = [dict(p, installed="2026-12-05T%02d:00:00Z" % n) for n, p in enumerate(packages)]
        self.assertEqual(len(self.rules(packages=slow)), anomalies.LEAST)

    def test_passwords_of_system_accounts(self):
        rows = [{"kind": "account", "account": "ann", "login": "yes", "uid": "1001", "admin": "no"}]
        rows += [{"kind": "password-age", "account": a, "last_change_day": "2026-12-05"} for a in ("ann", "daemon", "bin")]
        self.assertEqual(self.rules(accounts_keys=rows), [(1, "account ann"), (2, "password of ann"), (2, "passwords of accounts that cannot log on, 2026-12-05")])

    def test_a_unit_without_a_definition(self):
        """Asked only where the distribution's own folder was read; an instance is defined by its template."""
        unit = {"kind": "unit", "category": "B-47", "file": "", "active": "active"}
        rows = [dict(unit, name="evil.service"), dict(unit, name="getty@tty1.service"), dict(unit, name="gone.service", active="not-loaded"),
                {"kind": "unit", "category": "B-47", "name": "getty@.service", "file": "/usr/lib/systemd/system/getty@.service"}]
        self.assertNotIn(4, [r for r, _o in self.rules(persistence=rows)])
        read = {"q-vendor": {"status": "collected"}}
        self.assertEqual([x for x in self.rules(persistence=rows, read=read) if x[0] == 4], [(4, "unit evil.service")])

    def test_variables_of_a_cron_table(self):
        job = {"kind": "cron", "category": "B-46", "file": "/etc/crontab"}
        rows = [dict(job, name=v.split("=")[0], runs=v) for v in ("SHELL=/bin/sh", "MAILTO=root", "PATH=/sbin:/bin:/usr/sbin:/usr/bin", "LD_PRELOAD=/tmp/x", "PATH=/tmp:/bin")]
        self.assertEqual([o.split(": ")[1] for _r, o in self.rules(persistence=rows)], ["LD_PRELOAD=/tmp/x", "PATH=/tmp:/bin"])

    def test_a_group_over_several_visits(self):
        """A visit that reads less asks nothing new; one that finds a member more opens the question again."""
        def group(*names):
            return {"rule": 2, "category": "", "object": "changes in one go from %s" % names[0], "detail": "", "place": "x-1", "members": [["B-60", n, "2026-12-05T00:00:00Z"] for n in names]}
        d, one = {"rows": {}}, {"rule": 2, "category": "B-60", "object": "b", "detail": "installed at 2026-12-05T00:00:00Z", "place": "x-2"}
        self.assertEqual(anomalies.merge(d, "b-1", [group("a", "b")]), ["AN-001"])
        d["rows"]["AN-001"]["resolution"] = {"category": "statement"}
        self.assertEqual(anomalies.merge(d, "b-2", [one]), [])
        self.assertEqual(anomalies.merge(d, "b-3", [group("b")]), [])
        self.assertFalse(anomalies.is_open(d["rows"]["AN-001"]))
        self.assertEqual(anomalies.merge(d, "b-4", [group("b", "c")]), [])
        self.assertTrue(anomalies.is_open(d["rows"]["AN-001"]))
        self.assertEqual(len(d["rows"]["AN-001"]["members"]), 3)
        self.assertEqual(anomalies.merge(d, "b-5", [dict(one, detail="installed at 2026-12-09T00:00:00Z")]), ["AN-002"])

    def test_processes(self):
        p = {"pid": "9", "ppid": "1", "program": "kworker/0:1", "path": "/usr/bin/x"}
        self.assertEqual(self.rules(processes=[p]), [(9, "process kworker/0:1")])
        self.assertEqual(self.rules(processes=[dict(p, ppid="2", path="")]), [])
        self.assertEqual(self.rules(processes=[dict(p, program="x", path="/dev/shm/x"), dict(p, pid="10", program="x", path="/usr/bin/y", deleted="yes")]),
                         [(9, "process /dev/shm/x"), (9, "process /usr/bin/y")])

    def test_steps_and_load(self):
        self.assertEqual(self.rules(steps=[{"id": "p-x", "status": "failed (exit 1)"}, {"id": "p-y", "status": "collected"}]), [(6, "step p-x")])
        self.assertEqual(self.rules(skipped=["a", "b", "c", "d"]), [(13, "load")])
        self.assertEqual(self.rules(skipped=["a", "b", "c"]), [])

    def test_a_rebuild_that_did_not_happen(self):
        self.assertEqual(self.rules(offhost={"R-1": {"kind": "rebuild-record"}}), [(12, "rebuild record")])

    def test_the_register_keeps_an_id(self):
        d, a = {"rows": {}}, {"rule": 1, "category": "B-06", "object": "tcp/1", "detail": "x", "place": "listeners-1"}
        self.assertEqual(anomalies.merge(d, "b-1", [a]), ["AN-001"])
        d["rows"]["AN-001"]["resolution"] = {"category": "statement"}
        self.assertEqual(anomalies.merge(d, "b-2", [dict(a, place="listeners-9"), dict(a, object="tcp/2")]), ["AN-002"])
        self.assertEqual((d["rows"]["AN-001"]["first"], d["rows"]["AN-001"]["last"], d["rows"]["AN-001"]["resolution"]["category"]), ("b-1", "b-2", "statement"))
        self.assertEqual([i for i, r in d["rows"].items() if anomalies.is_open(r)], ["AN-002"])
        anomalies.merge(d, "b-3", [dict(a, detail="changed once more")])
        self.assertTrue(anomalies.is_open(d["rows"]["AN-001"]))
        self.assertEqual(d["rows"]["AN-001"]["earlier"][0]["resolution"]["category"], "statement")


class SeenOnRealMachines(unittest.TestCase):
    """Forms that no container showed."""

    def test_a_process_that_ended_while_it_was_read(self):
        rows, missed = [], []

        class Fake:
            base = None

            class b:
                steps = {"s0-proc": {"parts": [{"begin": 0.0}]}}
            either = staticmethod(lambda step, *_a: step)
            lines = staticmethod(lambda _t, step: [("a:1", b"10\t2\t\t\tI\t0\t69238880\tkworker/u8:0\t7"), ("a:2", b"11\t2\t0\t\tI\t0\t1\tx\t7"), ("a:3", b"x\t2\t\t\tI\t0\t1\tx\t7")]
                                 if step == "s0-proc" else [])
            add = staticmethod(lambda _t, place, **row: rows.append((place, row["pid"], row["uid"], row["account"])))
            miss = staticmethod(lambda _t, place: missed.append(place))
        keep = facts._accounts, facts._programs
        self.addCleanup(lambda: (setattr(facts, "_accounts", keep[0]), setattr(facts, "_programs", keep[1])))
        facts._accounts, facts._programs = (lambda f: {"0": "root"}), (lambda f, step: {})
        facts.parse_processes(Fake)
        self.assertEqual((rows[0], missed), (("a:1", "10", "", None), ["a:3"]))

    def test_the_gate_of_a_kernel_without_namespaces(self):
        """RHEL 5 has no word for what its kernel does not know; the line is read all the same."""
        line = "uid=0 euid=0 gid=0 caps=full nnp=unknown seccomp=unknown context=none ns-vs-pid1=unknown pidns=initial userns=initial hints=pid1:init,rootfs:ext3"
        self.assertEqual(bundles.GATES["RUNNING AS"].fullmatch(line).group("nnp"), "unknown")

    def test_the_age_of_a_kernel(self):
        """2.6.24 brought process spaces, 3.5 the map of user ids; the runner's own function, in the bash of this machine."""
        with open(os.path.join(kit.KIT_DIR, kit.RUNNER_FILE), encoding="utf-8") as fh:
            text = fh.read()
        parts = [re.search(r"(?ms)^%s\(\) \{.*?^\}" % name, text).group(0) for name in ("num", "cut_at", "kernel_before")]
        for release, want in (("2.6.18-348.el5", "yes yes"), ("2.6.32-754.el6.x86_64", "no yes"), ("3.10.0-1160.el7", "no no"), ("6.8.0-155-generic", "no no"), ("6.1", "no no"), ("odd", "no no")):
            code = "set -f\nword_of() { TEXT='%s'; }\n%s\nfor n in 2103320 3150848; do if kernel_before $n; then echo yes; else echo no; fi; done" % (release, "\n".join(parts))
            out = subprocess.run(["/bin/bash", "-c", code], stdout=subprocess.PIPE, check=True).stdout.decode().split()
            self.assertEqual(" ".join(out), want, release)

    def test_an_ended_start_script_in_the_login_table(self):
        shown = "                         Oct 28 08:12               802 id=si    term=0 exit=0"
        self.assertEqual([k for k, rx in facts._SESSIONS if rx.fullmatch(shown)], ["init-ended"])

    def test_a_cron_table_parted_with_tabs(self):
        data = b"17 *\t* * *\troot\tcd / && run-parts --report /etc/cron.hourly\n25 6 * * * root  test -x /a || b\n1 1 * * * root\n"
        self.assertEqual(parsers._entries(b"/etc/crontab", "cron", data),
                         [(0, b"crontab", b"root", b"cd / && run-parts --report /etc/cron.hourly"), (1, b"crontab", b"root", b"test -x /a || b"), (2, None, None, None)])


class Tokens(unittest.TestCase):
    def test_not_inside_a_longer_word(self):
        """An indicator is a literal: no character of it acts as a pattern, and a longer value is another value."""
        for kind, value, text, want in (("ip", "192.0.2.7", "from 192.0.2.7 port 1", True), ("ip", "192.0.2.7", "from 192.0.2.70", False), ("ip", "192.0.2.7", "1192.0.2.7", False),
                                        ("ip", "192.0.2.7", "192x0.2.7", False), ("domain", "evil.example", "GET EVIL.example/", True), ("domain", "evil.example", "evil.example.org", False),
                                        ("file_path", "/tmp/.x/run", "sh ./run", True), ("account", "ann", "joann", False), ("string", "a.*b", "axxb", False), ("string", "a.*b", "a.*b", True)):
            self.assertEqual(bool(indicators.token(kind, value).search(text)), want, (kind, value, text))


class FollowUp(Sealed):
    def back(self, **run):
        self.ready()
        self.ident = self.build(self.plan())
        self.bundle_back(self.ident, **run)
        return self.load()["packages"][self.ident]["returned"]["bundle"]

    def table(self, bid, name):
        with open(os.path.join(self.dir, "20_facts", bid, name), encoding="utf-8") as fh:
            return core.read_tsv(fh.name)

    def test_indicators(self):
        """Every indicator has a row that says what was searched; the screen shows ids and places, not values."""
        bid = self.back()
        rows = {r["indicator"]: r for r in self.table(bid, "indicators.tsv")}
        wanted = [i["id"] for i in brief_in.current(core.Workspace(self.dir))["indicators"]]
        self.assertEqual(sorted(rows), sorted(wanted))
        self.assertTrue(all(int(r["files"]) > 5 for r in rows.values() if r["type"] != "port"))
        self.assertNotIn("192.0.2.7", self.run_script("indicators.py", "--workspace", self.dir))

    def test_a_hit_after_the_eviction_stops_the_work(self):
        out = mk.outputs()
        out["pre-log-last"] = mk.edges([("/var/log/secure", b"2026-12-05T00:00:00Z web sshd: Accepted publickey for x from 192.0.2.7 port 4\n")], "/usr/bin/tail")
        keep, mk.outputs = mk.outputs, lambda **facts_: out
        try:
            bid = self.back()
        finally:
            mk.outputs = keep
        hit = next(r for r in self.table(bid, "indicators.tsv") if r["hits"] != "-")
        self.assertRegex(hit["hits"], r":\d+")
        stops = [s for s in self.load()["stops"].values() if s["cause"] == "indicator-after-eviction"]
        self.assertEqual(len(stops), 1)
        self.assertNotIn("192.0.2.7", json.dumps(stops))
        self.assertIn(8, [a["rule"] for a in self.load(os.path.join("40_verdicts", "anomalies.json"))["rows"].values()])
        self.run_script("indicators.py", "--workspace", self.dir)
        self.assertEqual(len(self.load()["stops"]), len({json.dumps(s) for s in self.load()["stops"].values()}))

    def compose(self, *steps, want=0):
        return self.run_script("spec.py", "compose", "--workspace", self.dir, *(["--steps"] if steps else []), stdin=json.dumps(list(steps)) if steps else "", want=want)

    def written(self):
        with open(os.path.join(self.dir, "02_packages", "composed-s2-1.spec"), "rb") as fh:
            return grammar.parse_spec(fh.read(), kit.load(self.kit_dir), mode="gap").steps

    def test_compose(self):
        """AC-S24: what is pending, by whole shipped sets; a heavy search is listed and left out; the first step says which host it is."""
        self.back()
        self.assertRegex(self.compose(), r"not searched yet: [B0-9, -]+; no bundle lists the mounted")
        first = self.written()
        self.assertFalse([s for s in first if s.template == "fs-walk"])
        self.assertTrue([s for s in first if s.id != "g1-ident"])

    def test_heavy_steps_are_left_out(self):
        out = mk.outputs()
        out["p-mounts"] = mk.many([("/proc/self/mounts", b"/dev/vda1 / xfs rw 0 0\n/dev/vdb1 /srv\\040data ext4 rw 0 0\nproc /proc proc rw 0 0\n")])
        keep, mk.outputs = mk.outputs, lambda **facts_: out
        try:
            self.back()
        finally:
            mk.outputs = keep
        out = self.compose()
        steps = self.written()
        self.assertEqual((steps[0].id, steps[0].params["set"]), ("g1-ident", "k-ident"))
        self.assertTrue(all(s.id.startswith("g1-") for s in steps))
        shapes = [specs._shape(s.template, s.params) for s in steps]
        self.assertEqual(len(shapes), len(set(shapes)))
        left = re.findall(r"left out, heavy: (\S+)", out)
        self.assertTrue(left)
        for name in left:
            self.assertFalse([s for s in steps if s.id.split(".")[0] == name], name)
        self.assertEqual([x["step"] for x in self.load()["heavy_left_out"]], left)

    def test_values_come_by_reference(self):
        bid = self.back()
        step = {"template": "fs-stat", "serves": "T-002"}
        self.assertIn("by reference", self.compose(dict(step, params={"path": "/home/d/x"}), want=1))
        self.assertIn("template, serves, params and refs", self.compose(dict(step, note="x"), want=1))
        self.assertIn("a fact row, a brief entry or a recorded answer", self.compose(dict(step, refs={"path": {"typed": "/x"}}), want=1))
        self.assertIn("BUNDLE TABLE-N", self.compose(dict(step, refs={"path": {"fact": "x", "column": "path"}}), want=1))
        self.assertIn("no entry", self.compose(dict(step, refs={"path": {"entry": "CH-99"}}), want=1))
        rows = facts.derive(__import__("lha.reading", fromlist=["x"]).registered_bundle(core.Workspace(self.dir), bid)[0]).rows["log-files"]
        n = next(k for k, r in enumerate(rows, 1) if r["type"] == "file")
        self.compose(dict(step, refs={"path": {"fact": "%s log-files-%d" % (bid, n), "column": "path"}}))
        added = [s for s in self.written() if s.params.get("path") == rows[n - 1]["path"]]
        self.assertEqual([s.serves for s in added], ["T-002"])
        with open(os.path.join(self.dir, "02_packages", "composed-s2-1.provenance.json"), encoding="utf-8") as fh:
            self.assertIn([added[0].id, "path", "observed", "%s log-files-%d" % (bid, n)], json.load(fh))


if __name__ == "__main__":
    unittest.main()
