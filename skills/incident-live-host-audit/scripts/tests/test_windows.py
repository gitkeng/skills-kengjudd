"""The Windows side: its kit, the way from a package to the tables, the rules over them, and what a person reads.

No Windows machine is needed: the bundle is made here in the form the runner writes. The chain on a real machine
is runner/test_chain_win.py.
"""
import copy
import hashlib
import json
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import make_bundles as mk                                   # noqa: E402
from helpers_audit import Case, block_of, core              # noqa: E402
import facts                                                # noqa: E402
import lint_kit                                             # noqa: E402
from lha import anomalies, bundle, criteria, grammar, judge, kit, lint_win, winparsers    # noqa: E402
from lha.catalogue import Catalogue                         # noqa: E402
from test_plan import WithVulnerability                     # noqa: E402

HOST, RUN, SID = "web-03", "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run", "S-1-5-21-1-2-3-"
NT = "SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion"
S32 = "C:\\Windows\\System32\\"


def service(name, line, pid=0, dll="", state="Stopped", **more):
    return dict({"name": name, "state": state, "start": "Auto", "account": "LocalSystem", "line": line, "image": line.split(" -")[0].strip('"'), "dll": dll, "pid": pid,
                 "modified": "2025-01-05T00:00:00Z", "created": "2025-01-05T00:00:00Z"}, **more)


def value(key, name, text, hive="LocalMachine"):
    return {"hive": hive, "view": "64", "key": key, "name": name, "state": "present", "type": "String", "value": text}


def task(path, actions, **more):
    return dict({"path": path, "enabled": True, "state": 3, "account": "S-1-5-18", "actions": actions, "file_modified": "2025-01-05T00:00:00Z",
                 "file_created": "2025-01-05T00:00:00Z", "sha256": "a" * 64}, **more)


# What an ordinary server says; a test adds to it.
PLAIN = {
    "ident": [{"kind": "os", "hostname": "WEB-03", "dns": HOST, "caption": "Example Server", "build": "20348", "ubr": "2340", "type": "Server", "arch": "64-bit",
               "installed": "2024-01-02T03:04:05Z", "boot": "2026-12-01T00:00:00Z", "machine_guid": "0F0F0F0F-0000-4000-8000-000000000001", "vendor": "Example", "uuid": "4C4C4544-0001"},
              {"kind": "adapter", "mac": "52:54:00:AA:BB:01", "addresses": "192.0.2.10"}],
    "clock": [{"kind": "clock", "utc": "2026-12-20T00:00:00Z", "zone": "SE Asia Standard Time"}],
    "net": [{"proto": "tcp", "address": "::", "port": 443, "state": "Listen", "pid": 4, "program": "System", "path": ""},
            {"proto": "tcp", "address": "0.0.0.0", "port": 49667, "state": "Listen", "pid": 900, "program": "svchost.exe", "path": S32 + "svchost.exe"}],
    "ps": [{"pid": 4, "ppid": 0, "name": "System", "start": "2026-12-01T00:00:00Z", "services": "", "path": "", "file": "unknown"},
           {"pid": 900, "ppid": 4, "name": "svchost.exe", "start": "2026-12-01T00:00:10Z", "services": "Schedule", "path": "", "file": "unknown"}],
    "svc": [service("Schedule", S32 + "svchost.exe -k netsvcs -p", 900, "%SystemRoot%\\system32\\schedsvc.dll", "Running")],
    "drivers": [{"name": "disk", "state": "Running", "start": "Boot", "path": S32 + "drivers\\disk.sys", "modified": "2025-01-05T00:00:00Z"}],
    "accounts": [{"kind": "account", "name": "Administrator", "sid": SID + "500", "disabled": True, "password_set": "2024-01-02T00:00:00Z"},
                 {"kind": "account", "name": "ops", "sid": SID + "1001", "disabled": False, "password_set": "2026-11-20T00:00:00Z"},
                 {"kind": "member", "group": "Administrators", "group_sid": "S-1-5-32-544", "member": "EXAMPLE\\Domain Admins", "sid": "S-1-5-21-9-9-9-512"},
                 {"kind": "member", "group": "Administrators", "group_sid": "S-1-5-32-544", "member": "WEB-03\\ops", "sid": SID + "1001"},
                 {"kind": "group", "group": "Administrators", "group_sid": "S-1-5-32-544", "state": "read", "members": 2}],
    "autorun": [value(RUN, "SecurityHealth", "%windir%\\system32\\SecurityHealthSystray.exe"), {"hive": "LocalMachine", "view": "64", "key": RUN + "Once", "state": "no-key"}],
    "sessions": [{"session": "5", "type": 10, "start": "2026-12-19T00:00:00Z", "account": "WEB-03\\ops"}, {"session": "3", "type": 5, "start": "2026-12-01T00:00:00Z", "account": "NT\\SYSTEM"}],
    "logs": [{"log": "Security", "state": "present", "enabled": True, "bytes": 4096, "records": 9, "oldest": "2026-10-01T00:00:00Z", "newest": "2026-12-20T00:00:00Z", "path": S32 + "winevt\\Logs\\Security.evtx"},
             {"log": "OpenSSH/Operational", "state": "absent"}],
    "tasks": [task("\\Microsoft\\Windows\\Defrag\\ScheduledDefrag", "%windir%\\system32\\defrag.exe -c")],
    "volumes": [{"kind": "volume", "name": "C:", "serial": "5A96C85C"}],
    "history": [{"kind": "line", "path": "C:\\Users\\ops\\h.txt", "line": 1, "text": "Get-Service"}],
}
AUDIT = "Machine Name,Policy Target,Subcategory,Subcategory GUID,Inclusion Setting,Exclusion Setting\r\n\r\n" + "".join(
    "WEB-03,System,%s,{%s-69AE-11D9-BED3-505054503030},%s,\r\n" % row for row in (("Logon", "0CCE9215", "Success and Failure"), ("Process Creation", "0CCE922B", "No Auditing"),
                                                                                ("Special Logon", "0CCE921B", "Erfolg")))


def evil(**more) -> dict:
    """An ordinary server with something added to the rows of a step."""
    out = copy.deepcopy(PLAIN)
    for k, extra in more.items():
        out[k] = out.get(k, []) + extra
    return out


class Win(Case):
    """Every test of this file works on the Windows kit; the module's word goes back afterwards."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, core, "OS", core.OS)
        core.OS = "windows"

    def bundle(self, says=PLAIN, mode="probe", echo=None, status=None):
        """{file: bytes} as the runner writes it, for the shipped spec of a mode."""
        k = kit.load()
        spec = k.shipped(mode)
        head = dict({"format": "lha-bundle/1", "kit-version": "1.0.0", "runner-sha256": hashlib.sha256(k.data[kit.WIN_RUNNER_FILE]).hexdigest(), "kit-sha256": k.hash,
                     "spec-sha256": core.sha256_bytes(spec.data), "nonce": "0a1b2c3d" + "e" * 24, "stage": spec.stage, "mode": mode, "plan": "0" * 64, "pid": "7",
                     "account": "WEB-03\\ops", "interpreter": "powershell 5.1 clr 4.0", "hash": "sha256"}, **(echo or {}))
        at = mk.when(2)
        clock = "HOSTCLOCK utc=%s local=%s zone=SE Asia Standard Time offset=+0700 uptime=%s"
        info = ["%s=%s" % x for x in head.items()] + [
            "GATE hostname host=%s ticket=%s match=yes" % (HOST, HOST), "GATE elevation elevated=yes sid=S-1-5-21-1-2-3-1001 account=WEB-03\\ops",
            "GATE engine version=5.1.1 mode=FullLanguage policy=RemoteSigned", "GATE audit-fail halt=no", "GATE inject autorun=0 debugger=0 appinit=0 appcert=0",
            "GATE sessions total=1 other=unknown waiting=unknown", "GATE load cpus=4 load1=0.10 load-pct=3 mem-avail-kib=9000000 mem-total-kib=16000000 over=none",
            "GATE place dir=C:\\lha others=none type=NTFS", clock % (at, at[:-1], "10.00"), "END BY: %s + 1020 s" % at,
            "GATE clock bracket=inside host=%s uptime=10" % at, clock % (at, at[:-1], "20.00"), "starts=1", "skipped (load): 0", "run=complete"]
        tree, rows, n = {}, [], 0
        for s in k.order(spec, mode):
            n += 1
            name = re.sub(r"^(?:pre|epi|p|q|f)-", "", s.id)
            data = AUDIT.encode() if s.id == "pre-audit" else "".join(json.dumps(r) + "\n" for r in says.get(name, [])).encode()
            word = (status or {}).get(s.id) or ("absent" if s.id == "keep-logs" else "collected" if data else "empty")
            rows += ["B\t%d\t%s\t0\t%s\t%s\t11.00\t1\t-\t-\t64" % (n, s.id, s.template, s.serves), "E\t%d\t%s\t0\t%s\t-\t-\t-\t-\t-\t11.10\t1\t-\tutf-8" % (n, s.id, word)]
            if data and word == "collected":
                tree["raw/%s.out" % s.id] = data
        tree["MANIFEST0.sha256"] = mk.manifest(tree)
        tree["RUNINFO.txt"] = ("\n".join(info) + "\nMANIFEST0 sha256=%s bytes=%d\n" % (core.sha256_bytes(tree["MANIFEST0.sha256"]), len(tree["MANIFEST0.sha256"]))).encode()
        tree["STEPS.tsv"] = ("\n".join(rows) + "\n").encode()
        tree["MANIFEST.sha256"] = mk.manifest(tree)
        return tree

    def facts(self, says=PLAIN, mode="probe"):
        folder = os.path.join(self.tmp, "b%d" % len(os.listdir(self.tmp)))
        mk.write_folder(folder, self.bundle(says, mode))
        return facts.derive(bundle.read(folder))

    def found(self, says=PLAIN, mode="probe", window="2026-11-02", **authorised):
        """{(rule, object)} of the rules over one bundle."""
        f = self.facts(says, mode)

        class Ws:
            audit = {"host_label": HOST, "offhost": {}}
        before = anomalies.brief_in.current
        self.addCleanup(setattr, anomalies.brief_in, "current", before)
        anomalies.brief_in.current = lambda ws: {"windows": [{"from": window}], "authorised": [
            {"host": HOST, "counts": True, "kind": k, "value": v, "id": "A-1"} for k, v in authorised.items()]}
        steps = [{"id": i, "status": s["status"]} for i, s in f.b.steps.items()]
        return anomalies.run(Ws, f, {"steps": steps, "skipped_load": [], "identity": {"class": "same-instance"}})


class Kit(Win):
    def test_the_released_kit(self):
        k = kit.load()
        self.assertIsInstance(k, kit.WindowsKit)
        self.assertEqual(k.hash, kit.RELEASE_WIN_KIT_SHA256)
        self.assertEqual(lint_kit.lint(k), [])
        for n in ("probe", "quick", "full", "quick-web-server", "full-web-server"):
            self.assertTrue(k.shipped(n).steps, n)
        fixed = [ln.split(" ")[0] for ln in re.findall(r"(?m)^((?:pre|epi)-[a-z]+ win-[a-z]+ B-\d\d.*)$", k.data[kit.WIN_RUNNER_FILE].decode())]
        self.assertEqual(fixed + ["pre-audit", "keep-logs", "run-kit-hash"], sorted(kit.WIN_FIXED_STEPS, key=(fixed + ["pre-audit", "keep-logs", "run-kit-hash"]).index))

    def test_one_bad_line_for_each_rule(self):
        good = kit.load()
        for rule, line in (("W01", "# caf\u00e9"), ("W02", "Export-Csv -Path x"), ("W03", "Remove-Item $x"), ("W03", "iex $x"), ("W03", "$k.SetValue('a', 1)"),
                           ("W04", "[IO.File]::WriteAllText('C:\\x', 'y')"), ("W05", "Run-Tool $s 'wevtutil.exe' @('cl', 'Security') 0 '' 60 1"), ("W06", "  function win-more {\n  }")):
            data = dict(good.data)
            text = data[kit.WIN_RUNNER_FILE].decode()
            place = "  function win-clock {" if rule == "W06" else "#region run"
            data[kit.WIN_RUNNER_FILE] = text.replace(place, line + "\n" + place, 1).encode()
            self.assertIn(rule, {r for r, _p, _t in lint_win.lint(kit.WindowsKit(good.path, data))}, line)
        data = dict(good.data)
        data["templates.tsv"] = re.sub(rb"(?m)^(24\twin-history\t.*?)\thistory\t", rb"\1\t-\t", data["templates.tsv"])
        self.assertIn("W07", {r for r, _p, _t in lint_win.lint(kit.WindowsKit(good.path, data))})

    def test_paths(self):
        for good in ("C:\\Windows\\System32\\x.exe", "D:\\Data", "C:\\Program Files (x86)\\A b\\c.dll", "C:\\\u0e44\u0e17\u0e22\\a"):
            self.assertTrue(grammar.is_type("path", good), good)
        for bad in ("/etc/passwd", "\\\\server\\share\\x", "C:", "C:/x", "C:\\a\\..\\b", "C:\\a.\\b", "C:\\a:stream", "C:\\a*", "C:\\a\tb", "\\\\?\\C:\\x"):
            self.assertFalse(grammar.is_type("path", bad), bad)
        self.assertTrue(grammar.under("c:\\windows\\Temp", "C:\\Windows"))
        self.assertFalse(grammar.under("C:\\Windows2", "C:\\Windows"))
        step = grammar.Step("g1-win-path", "win-path", "B-32", "c8", {"path": "C:\\Users\\Public\\x.exe"})
        self.assertIn(b"\tpath=C:\\Users\\Public\\x.exe\n", grammar.render_spec("s2-1", [step], kit.load(), mode="gap"))

    def test_the_designs(self):
        self.assertEqual(criteria.library_problems(), [])
        lib = criteria.library()
        self.assertNotIn("setting-sshd/1", lib.designs)
        collects = " ".join(e["collect"] for d in lib.designs.values() for e in d["elements"])
        self.assertNotRegex(collects, r"\b(?:fs-|rd-|cfg-|ps-|cp-log|jr-)")
        for name, c in lib.categories.items():                      # what is not collected is said, in both languages
            for lang in ("th", "en"):
                say = Catalogue(lang)
                self.assertTrue(say("plan.cat." + name))
                if c["v1"] != "yes":
                    self.assertTrue(say("plan.gap." + name), name)
        core.OS = "linux"
        self.assertIn("setting-sshd/1", criteria.library().designs)

    def test_the_texts(self):
        for lang in ("th", "en"):
            say = Catalogue(lang)
            shown = [say("plan.cat.B-%02d" % n) for n in range(1, 79)] + [say("decl.expires.%d" % n) for n in range(1, 12)]
            self.assertNotRegex("\n".join(shown), r"(?i)systemd|sudo|/proc|iptables|\bPAM\b|BPF")


class Tables(Win):
    def test_identity_and_processes(self):
        f = self.facts()
        row = f.rows["identity"][0]
        self.assertEqual((row["os_id"], row["release"], row["kernel"], row["hostname"]), ("windows-server", "10.0.20348", "20348.2340", HOST))
        self.assertEqual({r["kind"] for r in f.rows["identifiers"]}, {"mac", "hostname", "machine-id", "product-uuid", "volume-uuid"})
        svchost = next(r for r in f.rows["processes"] if r["pid"] == "900")
        self.assertEqual((svchost["path"], svchost["deleted"]), (S32 + "svchost.exe", "no"))       # Windows shows no file for it; the service manager does
        self.assertEqual([r["proto"] for r in f.rows["listeners"]], ["tcp6", "tcp"])
        self.assertEqual({r["account"]: r["kind"] for r in f.rows["sessions"] if r["kind"] != "boot"}, {"ops": "user", "SYSTEM": "service"})
        self.assertEqual(f.unread, [])

    def test_accounts(self):
        rows = self.facts().rows["accounts-keys"]
        self.assertEqual([(r["account"], r["uid"], r["admin"], r["login"]) for r in rows if r["kind"] == "account"], [("Administrator", "500", "no", "no"), ("ops", "1001", "yes", "yes")])
        self.assertEqual([r["account"] for r in rows if r["kind"] == "member"], ["EXAMPLE\\Domain Admins"])
        says = evil(accounts=[{"kind": "group", "group": "Administrators", "group_sid": "S-1-5-32-544", "state": "unread"}])
        self.assertEqual({r["admin"] for r in self.facts(says).rows["accounts-keys"] if r["account"] == "Administrator" and r["kind"] == "account"}, {"unknown"})

    def test_the_audit_policy_in_another_language_is_unknown(self):
        cover = {r["class"]: r["recorded"] for r in self.facts().rows["log-coverage"] if r["log"] == "Security"}
        self.assertEqual(cover, {"logon": "yes", "program-start": "no", "privilege": "unknown"})

    def test_a_line_that_is_no_json_is_counted(self):
        folder = os.path.join(self.tmp, "odd")
        tree = self.bundle()
        tree["raw/pre-net.out"] += b"not json\n[1]\n"
        for name in ("MANIFEST0.sha256", "MANIFEST.sha256", "RUNINFO.txt"):
            tree.pop(name) if name == "MANIFEST.sha256" else None
        keep = {n: d for n, d in tree.items() if n.startswith("raw/")}
        tree["MANIFEST0.sha256"] = mk.manifest(keep)
        tree["RUNINFO.txt"] = re.sub(rb"MANIFEST0 .*\n", b"MANIFEST0 sha256=%s bytes=%d\n" % (core.sha256_bytes(tree["MANIFEST0.sha256"]).encode(), len(tree["MANIFEST0.sha256"])), tree["RUNINFO.txt"])
        tree["MANIFEST.sha256"] = mk.manifest(tree)
        mk.write_folder(folder, tree)
        f = facts.derive(bundle.read(folder))
        self.assertEqual(f.state("listeners"), "partly-parsed")
        self.assertEqual(sum(t == "listeners" for t, _p in f.unread), 2)

    def test_control_characters_of_the_host_are_escaped(self):
        f = self.facts(evil(svc=[service("a\u202eb\u001b[2J", "C:\\x.exe")]))
        name = f.rows["persistence"][1]["name"]
        self.assertNotRegex(name, "[\u202e\u001b]")

    def test_a_line_as_a_pattern_reads_it(self):
        line = json.dumps({"name": "x", "line": "C:\\Tools\\Run.exe -k", "data": {"n": 1}}).encode()
        self.assertEqual(winparsers.flat(line), b"name=x  line=C:\\Tools\\Run.exe -k  n=1")
        rx = criteria.compile_pattern("names-path", "c:\\tools\\run.exe")[0]
        self.assertTrue(rx.fullmatch(winparsers.flat(line).decode()))
        self.assertFalse(rx.fullmatch("line=C:\\Tools\\Run.exe2"))


class Rules(Win):
    def objects(self, says=PLAIN, **more):
        return [(a["rule"], a["category"], a["object"]) for a in self.found(says, **more)]

    def test_an_ordinary_server_raises_few_questions(self):
        got = self.objects()
        self.assertEqual(sorted(got), sorted([(1, "B-06", "tcp/443"), (1, "B-06", "tcp/dynamic of svchost.exe"), (1, "B-38", "account ops"), (3, "B-38", "rights of ops"), (3, "B-38", "rights of EXAMPLE\\Domain Admins"),
                               (2, "B-39", "password of ops"),
                               (1, "B-46", "B-46: every task that starts from a folder of the system"), (1, "B-47", "B-47: every service that starts from a folder of the system"),
                               (1, "B-52", "B-52: every driver that starts from a folder of the system")]))
        self.assertNotIn((1, "B-06", "tcp/443"), self.objects(listener="tcp/443"))

    def test_each_way_to_stay_is_asked_about_by_itself(self):
        for step, row, want in (
                ("svc", service("Updater", "C:\\Users\\Public\\u.exe"), (1, "B-47", "service Updater: C:\\Users\\Public\\u.exe")),
                ("svc", service("Quiet", "C:\\q.exe", state="registry-only"), (4, "B-47", "service Quiet")),
                ("svc", service("Dll", S32 + "svchost.exe -k x", dll="C:\\ProgramData\\e.dll"), (1, "B-47", "service Dll: %ssvchost.exe -k x ; dll C:\\ProgramData\\e.dll" % S32)),
                ("svc", service("Shell", S32 + "cmd.exe /c start x"), (1, "B-47", "service Shell: %scmd.exe /c start x" % S32)),
                ("tasks", task("\\Sync", "powershell.exe -w hidden -c x"), (1, "B-46", "task \\Sync: powershell.exe -w hidden -c x")),
                ("tasks", {"path": "\\Gone", "state": "no-descriptor"}, (4, "B-46", "task \\Gone")),
                ("tasks", {"path": "\\Left", "state": "cache-only"}, (4, "B-46", "task \\Left")),
                ("autorun", value(RUN, "upd", "C:\\ProgramData\\u.exe"), (1, "B-48", "upd in LocalMachine\\%s: C:\\ProgramData\\u.exe" % RUN)),
                ("wmi", {"namespace": "root/subscription", "class": "CommandLineEventConsumer", "name": "c", "command": "x.exe"}, (1, "B-49", "c in root/subscription CommandLineEventConsumer: x.exe")),
                ("ps", {"pid": 77, "ppid": 4, "name": "svchost.exe", "start": "2026-12-01T00:00:10Z", "path": "C:\\ProgramData\\svchost.exe", "file": "present"}, (9, "B-14", "process C:\\ProgramData\\svchost.exe")),
                ("ps", {"pid": 78, "ppid": 4, "name": "a.exe", "start": "2026-12-01T00:00:10Z", "path": "C:\\Windows\\Temp\\a.exe", "file": "present"}, (9, "B-14", "process C:\\Windows\\Temp\\a.exe")),
                ("net", {"proto": "tcp", "address": "::", "port": 4444, "pid": 99, "program": "", "path": ""}, (9, "B-07", "tcp/4444"))):
            self.assertIn(want, self.objects(evil(**{step: [row]})), want[2])

    def test_the_keys_that_decide_a_logon(self):
        logon, ifeo = NT + "\\Winlogon", NT + "\\Image File Execution Options\\sethc.exe"
        plain = [value(logon, "Shell", "explorer.exe"), value(logon, "Userinit", "C:\\Windows\\system32\\userinit.exe,"), value(logon, "DefaultUserName", "ops")]
        bad = [value(logon, "Shell", "explorer.exe, C:\\x.exe"), value(ifeo, "Debugger", "cmd.exe"), value(NT + "\\Windows", "AppInit_DLLs", "C:\\x.dll")]
        got = [o for o in self.objects(dict(PLAIN, hijack=plain + bad), mode="quick") if o[1] in ("B-50", "B-51", "B-53")]
        self.assertEqual([(c, o.split(" in ")[0]) for _r, c, o in got], [("B-50", "Shell"), ("B-53", "Debugger"), ("B-51", "AppInit_DLLs")])

    def test_a_task_of_windows_that_hands_a_line_on_keeps_its_line_in_the_group(self):
        a = next(a for a in self.found(evil(tasks=[task("\\Microsoft\\Windows\\X\\Y", S32 + "rundll32.exe evil.dll,Go")])) if "hands a line" in a["object"])
        self.assertEqual(a["members"][0][1], "\\Microsoft\\Windows\\X\\Y: %srundll32.exe evil.dll,Go" % S32)

    def test_what_a_failing_service_starts(self):
        row = service("Quiet", S32 + "svchost.exe -k x", failure="C:\\ProgramData\\f.exe")
        self.assertIn((1, "B-47", "service Quiet: %ssvchost.exe -k x ; on failure C:\\ProgramData\\f.exe" % S32), self.objects(evil(svc=[row])))

    def test_a_row_that_only_says_where_a_listing_ended_is_no_entry(self):
        says = evil(tasks=[{"path": "C:\\x", "state": "cut"}], autorun=[{"kind": "profile", "path": "C:\\Users\\a", "state": "hive-not-loaded"}])
        self.assertEqual(self.objects(says), self.objects())
        self.assertEqual(self.facts(says).unread, [])

    def test_web_requests_that_look_like_an_attack(self):
        def ask(path, status, count, odd, clients, **more):
            return dict({"kind": "request", "site": "Shop", "method": "GET", "path": path, "status": status, "count": count, "odd": odd, "clients": clients,
                         "first": "2026-12-05T01:00:00Z", "last": "2026-12-05T01:09:00Z"}, **more)
        def asked(*rows, mode="quick-web-server"):
            return [a for a in self.found(dict(PLAIN, iisreq=list(rows)), mode=mode) if a["rule"] == 15]
        self.assertEqual(asked(ask("/", "200", 9, 0, "192.0.2.1")), [])
        got = asked(ask("/a/../b", "404", 1, 1, "198.51.100.7"), ask("/c/../d", "404", 2, 2, "198.51.100.7"), ask("/", "200", 5, 0, "198.51.100.7"))
        self.assertEqual([(a["category"], a["object"]) for a in got], [("B-71", "web requests that look like an attack from 198.51.100.7")])
        self.assertIn("3 request(s) to Shop from 2026-12-05T01:00:00Z to 2026-12-05T01:09:00Z, answered 404 3;", got[0]["detail"])
        self.assertIn("none was answered with a page", got[0]["detail"])
        # the row of a page many ask for names who sent the odd ones, and an answer that is a page is told
        got = asked(ask("/x.asp", "200", 640, 2, "192.0.2.1 198.51.100.7", odd_clients="198.51.100.7=2", odd_first="2026-12-06T00:00:00Z", odd_last="2026-12-06T00:00:01Z"))
        self.assertEqual([a["object"] for a in got], ["web requests that look like an attack from 198.51.100.7"])
        self.assertIn("2 request(s) to Shop from 2026-12-06T00:00:00Z", got[0]["detail"])
        self.assertIn("2 were not refused: read them first", got[0]["detail"])
        # an older bundle does not name them: the row is asked about with all who asked
        self.assertEqual([a["object"] for a in asked(ask("/x.asp", "200", 640, 2, "192.0.2.1 198.51.100.7"))], ["web requests that look like an attack from one of 192.0.2.1 198.51.100.7"])
        # a crowd is one question that keeps its members, with the ones that were not refused by themselves
        crowd = [ask("/../%d" % n, "404", 1, 1, "198.51.100.%d" % n) for n in range(1, 40)] + [ask("/../z", "500", 1, 1, "203.0.113.9")]
        got = asked(*crowd)
        self.assertEqual(sorted(len(a.get("members", [])) for a in got), [0, 39])
        self.assertEqual(len(asked(*crowd, mode="full-web-server")), 2)

    def test_a_firewall_rule_that_opens_nearly_everything(self):
        def rule(n, text):
            return dict(value("SYSTEM\\FirewallRules", n, "v2.31|" + text + "|"))
        base = "Action=Allow|Active=TRUE|Dir=In|"
        def asked(text):
            return [a["object"] for a in self.found(dict(PLAIN, fwrules=[rule("r", text)]), mode="full") if a["rule"] == 16]
        want = ["firewall rule wide"]
        for text in ("Protocol=6|LPort2_10=1024-65535|Name=wide", "Protocol=6|Name=wide", "Name=wide", "Protocol=17|LPort=80|LPort2_10=2000-9000|Name=wide"):
            self.assertEqual(asked(base + text), want, text)
        for text in ("Protocol=6|LPort2_10=61000-62000|Name=ftp", "Protocol=6|LPort=443|Name=web", "Protocol=6|RA4=LocalSubnet|Name=near", "Protocol=6|App=C:\\x.exe|Name=one", "Protocol=6|Svc=x|Name=svc",
                     "Protocol=58|Name=icmp", "AppPkgId=S-1-15-2-1|Name=store"):
            self.assertEqual(asked(base + text), [], text)
        for text in ("Action=Allow|Active=FALSE|Dir=In|Name=off", "Action=Allow|Active=TRUE|Dir=Out|Name=out", "Action=Block|Active=TRUE|Dir=In|Name=shut"):
            self.assertEqual(asked(text), [], text)

    def test_web_files_changed_in_the_window(self):
        def file(path, modified, **more):
            return dict({"site": "Shop", "path": path, "state": "present", "bytes": 5, "modified": modified, "created": "2025-01-05T00:00:00Z", "sha256": "b" * 64}, **more)
        rows = [file("C:\\shop\\a.asp", "2026-12-05T00:00:00Z"), file("C:\\shop\\a.asp", "2026-12-05T00:00:00Z", site="Two"), file("C:\\shop\\old.asp", "2025-02-05T00:00:00Z"),
                {"kind": "webconfig", "file": "C:\\shop\\web.config", "name": "Perl", "path": "*.pl"}]
        got = [a for a in self.found(dict(PLAIN, iiscontent=rows), mode="quick-web-server") if a["category"] == "B-70"]
        self.assertEqual([(a["rule"], a["object"]) for a in got], [(2, "C:\\shop\\a.asp")])

    def test_a_log_that_begins_after_the_window(self):
        self.assertIn((5, "B-63", "log Security"), self.objects(window="2026-09-01"))
        self.assertNotIn((5, "B-63", "log Security"), self.objects())


class Deciding(Win):
    def test_names(self):
        same = judge._same
        self.assertTrue(same("program", "C:\\Tools\\Agent.EXE", "agent"))
        self.assertTrue(same("name", "\\Vendor\\Sync", "sync"))
        self.assertTrue(same("account", "EXAMPLE\\Ops", "ops"))
        self.assertFalse(same("account", "ops", "EXAMPLE\\ops"))
        self.assertTrue(same("path", "C:\\A\\b.exe", "c:\\a\\B.exe"))

    def test_a_socket_on_ipv6_alone_is_open(self):
        rows = self.facts().rows
        c = criteria.parse_conditions("listeners.port [proto=tcp] excludes 443")[0]
        for core.OS in ("windows", "linux"):
            self.assertEqual(judge.decide(c, lambda name: rows[name], False)[0], False, core.OS)

    def test_a_protected_process_does_not_block_an_answer(self):
        c = criteria.parse_conditions("processes.path excludes C:\\x.exe")[0]
        rows = self.facts().rows
        self.assertEqual(judge.decide(c, lambda name: rows[name], False)[0], True)
        rows = self.facts(evil(ps=[{"pid": 5, "ppid": 4, "name": "odd.exe", "start": "2026-12-01T00:00:10Z", "path": "", "file": "unknown"}],
                               args=[{"pid": 5, "ppid": 4, "name": "odd.exe", "start": "2026-12-01T00:00:10Z", "line": ""}])).rows
        with self.assertRaises(judge.Undecided):
            judge.decide(c, lambda name: rows[name], False)


    def test_a_step_that_looked_back_too_short_a_time_is_partial(self):
        import plan
        self.assertEqual(plan.grade_part("collected", "", "since=2026-10-01"), ("complete", ""))
        self.assertEqual(plan.grade_part("collected", "", "since=2026-12-01 since-after-window"), ("partial", "since-after-window"))
        self.assertEqual(plan.grade_part("collected", "", "since=2026-10-01 runner-limit"), ("partial", "runner-limit"))
        self.assertTrue(bundle.NOTES.fullmatch("since=2026-10-01 runner-limit errors=3"))


class Chain(WithVulnerability):
    """Answers, plan, package, a made bundle and its intake, by the scripts themselves."""

    def setUp(self):
        super().setUp()
        self.addCleanup(setattr, core, "OS", "linux")

    def ready(self, **answers):
        self.start(**dict({"os_family": "windows", "privilege_path": "elevated", "expect_hostname": HOST, "role_list": "none", "host_os": "Example Server", "collection_account": "ops"}, **answers))
        self.freeze(self.inputs())

    def built(self):
        sheet = self.sheet(self.run_script("package.py", "plan", "--workspace", self.dir, "probe"))
        ident = re.search(r"build-(p-[0-9a-f]{16})", sheet).group(1)
        self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin=block_of(sheet))
        return ident, os.path.join(self.dir, "02_packages", ident)

    def test_from_answers_to_tables(self):
        self.ready()
        ident, folder = self.built()
        papers = {n: open_text(os.path.join(folder, n)) for n in ("card.en.md", "hand-typed.en.md", "declaration.en.md", "build-%s.sheet.txt" % ident)}
        for name, text in papers.items():
            self.assertNotRegex(text, r"\bsudo\b|/root|/etc/|/bin/|systemd|sshd →|auditd", name)
        front = papers["card.en.md"].split("STEP CARD - BACK")[0]
        self.assertIn("powershell.exe -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File C:\\lha\\s0\\kit\\lha-collect.ps1 -Out C:\\lha\\out-s0\n", front)
        self.assertIn("'*S-1-5-32-544:(OI)(CI)F'", front)
        ticket = grammar.parse_ticket(core.read_bytes(os.path.join(folder, "package", "ticket")))
        maker = Win("setUp")
        core.OS = "windows"
        tree = maker.bundle(evil(svc=[service("Updater", "C:\\Users\\Public\\u.exe")]), echo={"nonce": ticket["nonce"], "plan": ticket["plan"]})
        name = "b%s-s0" % ticket["nonce"][:8]
        path = os.path.join(self.tmp, name + ".tar.gz")
        core.write_file(path, mk.archive(name, tree))
        self.run_script("receive.py", "expect", "--workspace", self.dir, "--block", stdin="EXPECT %s-s0\nhash %s\nclock %s\nroute read-out\nby Busaba Example\nchannel ssh-copy encrypts yes\n" % (
            ticket["nonce"][:8], core.sha256_bytes(tree["MANIFEST.sha256"]), mk.when(2)))
        out = self.run_script("receive.py", "ingest", "--workspace", self.dir, path)
        for line in (r"run +complete", r"account +as consent C3 says", r"kit; runner file +match; match", r"host +same-instance", r"restricted +[1-9]\d* files moved", r"0 missing, 0 DIFFER", r"counts against it: nothing"):
            self.assertRegex(out, line)
        moved = os.listdir(os.path.join(self.dir, "11_restricted", self.load()["packages"][ident]["returned"]["bundle"], "raw"))
        self.assertTrue({"pre-ps.out", "pre-svc.out", "p-tasks.out", "p-history.out"} <= set(moved), moved)
        shown = self.run_script("facts.py", "show", "anomalies", "--workspace", self.dir)
        self.assertIn("service Updater", shown)
        self.run_script("plan.py", "coverage", "--workspace", self.dir)
        self.run_script("verdict.py", "set", "--workspace", self.dir)
        self.assertEqual(ticket["preserve-since"], "2026-10-01T00:00:00Z")          # the window of the brief, a month wider

    def test_what_does_not_go_together_is_refused(self):
        self.ready(privilege_path="sudo")
        self.assertIn("privilege-path is elevated on a Windows host", self.run_script("package.py", "plan", "--workspace", self.dir, "probe", want=1))
        self.fill(os_family="windows", privilege_path="elevated", expect_hostname=HOST, role_list="none")
        for extra in (("--withhold", "p-tasks"), ("--pack-later",), ("--retrieve", "stream")):
            self.assertIn("on Windows the collector packs by itself", self.run_script("package.py", "plan", "--workspace", self.dir, "probe", *extra, want=1))
        self.assertIn("one new folder at the root", self.audit("set", "work-directory", "C:\\a\\b", "--by", "Anan Example", want=1))
        self.assertIn("work-directory = D:\\audit", self.audit("set", "work-directory", "D:\\audit", "--by", "Anan Example"))
        self.audit("set", "collection-account", "EXAMPLE\\ops", "--by", "Anan Example")
        printed = self.run_script("package.py", "plan", "--workspace", self.dir, "probe")
        self.assertIn("D:\\audit\\s0", printed)
        self.assertIn("C:\\Users\\ops", printed)

    def test_the_thai_papers(self):
        self.ready(language="th")
        ws = self.ws()
        ws.audit["language"] = "th"
        ws.save()
        _ident, folder = self.built()
        for name in ("card.th.md", "hand-typed.th.md", "declaration.th.md"):
            self.assertRegex(open_text(os.path.join(folder, name)), "[\u0e01-\u0e2e]{4}")


def open_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


if __name__ == "__main__":
    unittest.main()
