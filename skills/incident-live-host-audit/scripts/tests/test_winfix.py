"""The field fix of the Windows kit: what a changed step may hold, and the way from a failed step to a package."""
import os
import re
import sys
import unittest

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import make_bundles as mk                                   # noqa: E402
from helpers_audit import block_of, core                    # noqa: E402
from lha import grammar, kit, winfix                        # noqa: E402
from test_windows import PLAIN, Chain as WindowsChain, Win, open_text     # noqa: E402

# One line each, added at the end of a step. The first word is the step.
REFUSED = r"""
win-share iex $x
win-share remove-item 'x'
win-share return ri 'x'
win-share $z = ri 'x'
win-share $z = (ri 'x')
win-share if (ri x) { }
win-share try { icim x } catch { }
win-share $z = @{ a = iex 'x' }
win-share Row @{ a = (calc) }
win-share Row @{ a = "$(calc)" }
win-share Row @{ a = "$($s.Delete())" }
win-share cmd /c dir
win-share ./cmd.exe /c calc
win-share /Windows/System32/cmd.exe /c calc
win-share . $s
win-share & 'cmd'
win-share $z = 'a'#' ; cmd /c calc #'
win-share $z = 1,#'
win-share $z = 1 # note
win-share $s | % { $_ }
win-share $s | ForEach-Object Delete
win-share $s | ForEach-Object('Delete')
win-share filter x { 1 }
win-share function Near { $true }
win-share trap { 1 }
win-share while (1) { }
win-share try { } finally { }
win-share do { } while (1)
win-share 'x' > 'y'
win-share $z = 'x' > 'y'
win-share $z = $s.Delete()
win-share $z = $s. Delete()
win-share $z = $s.Trim ()
win-share $z = $s.Trim{1}
win-share $z = $s."Delete"()
win-share $z = $s.$z()
win-share $z = $s.$('Delete')()
win-share $z = $s.PSObject.Methods['Delete'].Invoke()
win-share $z = $s.Replace('a', 'b')
win-share $s.Name = 'x'
win-share $s = 1
win-share $z.Name = 'x'
win-share $z, $s = 1, 2
win-share $z = [IO.File]::Exists('//192.0.2.5/s/x')
win-share $z = [string][wmi]'//srv/root/cimv2:x=1'
win-share $z = [ string]'x'
win-share $z = [scriptblock]'x'
win-share $z = 'x' -as 'Net.WebClient'
win-share $z = New-Object Net.WebClient
win-share $z = New-Object('IO.FileStream') 'C:/x', 'Create'
win-share $z = Get-CimInstance Win32_Product
win-share $z = Get-CimInstance Win32_QuickFixEngineering
win-share $z = Get-CimInstance Win32_ShadowCopy
win-share $z = Get-CimInstance Win32_UserAccount
win-share $z = Get-CimInstance 'Win32_Share'
win-share $z = Get-CimInstance('Win32_Share')
win-share $z = Get-CimInstance Win32_Share -ComputerName 'h'
win-share $z = Get-CimInstance Win32_Share -Comp:srv
win-share $z = Get-CimInstance Win32_Share -Namespace '//h/root'
win-share $z = Get-CimInstance Win32_Share -Filter "$s"
win-share $z = Get-CimInstance Win32_Share -OperationTimeoutSec 999
win-share $z = Get-CimInstance @z
win-share $z = Get-ChildItem 'C:\'
win-share $z = Test-Path 'C:\x'
win-share $z = Near 'C:'
win-share $z = $ExecutionContext
win-share $z = $NearBy
win-share $z = $env:PATH
win-share $z = ${env:PATH}
win-share $env:PATH = 'x'
win-share $script:Info = 1
win-share $function:Near = { $true }
win-share $NearBy['c:'] = $true
win-share $ErrorActionPreference = 'Stop'
win-share $PSDefaultParameterValues = @{ }
win-share $psx = 1
win-share $ofs = 'x'
win-share $z = { 1 }
win-share $z = `$s
win-share $z = 'a' * 100000000
win-share $z = 1..100000000
win-share continue
win-share break
win-share throw 'x'
win-share Stop-Step 'absent'
win-share Import-Module x
win-share <# x #>
win-share ;$z = 1
win-share $z = Get-CimInstance Win32_Service -Property\n    calc
win-share $z = Get-CimInstance Win32_Service -Property Name\n    powershell -Filter '; calc'
win-share $z = Get-CimInstance\n    Win32_Service
win-share $z =\n    'x'
win-share $z = 'x'\n    + 'y'
win-share Row @{ kind = 1\n , 2 }
win-share if ($s)\n    { $z = 1 }
win-share $z = (Get-CimInstance Win32_Share | Select-Object\n    -First 5)
win-share $z = @(1, 2); $zz = $z + $z
win-share $z = 'a'; $zz = "$z$z"
win-share if ($s.Name -match '.*.*.*.*.*!') { $z = 1 }
win-share Row @{ kind = $s }
win-proc Row @{ kind = $p }
win-iis if ($ask -like '*password=a*') { $z = 1 }
win-share $z = '{0,900000000}' -f 1
win-share $z = 'aa' -replace 'a', 'aaaaaaaaaa'
win-share # a note
win-share #Requires -Modules \\192.0.2.5\s\m.psm1
win-share #Requires -Version 9.0
win-share # SIG # Begin signature block
win-share Row @{ kind = 'a'; Kind = 'b' }
win-share $z = $z + 'x'
win-share $z += $z
win-share $z = 'x'; $zz = "$z$z"; $z = "$zz$zz"
win-share if ($s.Name -match '^(\s*[^#]+)+$') { $z = 1 }
win-share if ($s.Name -match $s.Path) { $z = 1 }
win-share $z = Get-CimInstance Win32_Process
win-share Row @{ kind = $s.PSComputerName }
win-share Write-Error "$_"
win-iis Row @{ kind = $x.OuterXml }
win-iis Write-Error "$($x.OuterXml)"
win-iis $z = $x
win-iis foreach ($z in $x) { Row @{ kind = $z } }
win-iis if (($x).InnerXml -like 'a*') { $z = 1 }
win-reg Write-Error "$($pw.value)"
win-reg $z = $pw.value
win-reg $z = $pw
win-reg if ($pw.value -like 'a*') { $z = 1 }
win-proc Row @{ kind = $p.CommandLine }
win-path Row @{ kind = $a.Owner }
win-acct $a = [ADSI]'WinNT://srv/a,user'
win-event EventRows @{ Path = '//192.0.2.5/s/x.evtx' } 10
win-iis $x.Load('http://192.0.2.5/')
win-iis $x.XmlResolver = $s
win-path $d.MoveTo{1}
win-path $path = 'D:\x'
win-task $t.Enabled = $false
win-task $t.'Enabled' = $false
win-task $z = $s.GetFolder('\')
win-hotfix if ($n -match 'x') { $z = 1 }
"""
ALLOWED = r"""
win-share $z = 1
win-share $z = "$($s.Name)"; Row @{ kind = 'x'; v = [string]$z }
win-share if ($null -eq $s -or -not $s.Path) { Write-Error 'nothing was read' }
win-share if ($s.Name -like 'a*') { $z = 1 } elseif ($s.Name -in 'b', 'c') { $z = 2 } else { $z = 3 }
win-share foreach ($z in (Get-CimInstance Win32_Share -Filter 'Type=0' -Property Name, Path -ErrorAction Stop | Select-Object -First 50)) { Row @{ kind = 'share'; name = $z.Name } }
win-share try { foreach ($z in @(Get-CimInstance MSFT_NetRoute -Namespace 'root/standardcimv2')) { if ($z.Store -ne 1) { continue }; Row @{ to = $z.DestinationPrefix } } } catch { Write-Error "$_" }
win-hotfix if ($k -eq 'x') { return }
"""
# (step, text of the release, text of the fix, whether it is taken)
CHANGES = (
    ("win-hotfix", "for_(KB\\d+|RollupFix)", "for_(KB\\d+|RollupFix\\w*)", True),
    ("win-ident", "'IPEnabled=True'", "'IPEnabled=True AND DHCPEnabled=True'", True),
    ("win-share", "name = $s.Name;", "name = $s.Name; note = \"$($s.Description)\";", True),
    ("win-share", "type = \"$($s.Type)\"", "type = [string]$s.Type", True),
    ("win-share", "Get-CimInstance Win32_Share)", "Get-CimInstance Win32_Share -OperationTimeoutSec 60 -ErrorAction Stop)", True),
    ("win-route", "(Get-NetRoute)", "(Get-NetRoute | Select-Object -First 5000)", True),
    ("win-route", "(Get-NetRoute)", "(Get-NetRoute | Remove-NetRoute)", False),
    ("win-route", "(Get-NetRoute)", "(Get-NetRoute -CimSession 'h')", False),
    ("win-route", "(Get-NetRoute)", "(Get-NetRoute -ErrorAction Stop)", True),
    ("win-route", "(Get-NetNeighbor |", "(Get-NetNeighbor -ErrorAction Stop |", True),
    ("win-changed", "Walk $d $deep 5000 $since", "Walk $d $deep 2000 $since", True),
    ("win-changed", "Walk $d $deep 5000 $since", "Walk $d $deep 9000 $since", False),
    ("win-event", "StartTime = $since } 20000", "StartTime = $since } 4000", True),
    ("win-event", "Id = 104,", "Id = 103,", False),
    ("win-reg", "value = '<not read>'", "value = $pw.value", False),
    ("win-proc", "if ($q -eq 'args')", "Row @{ x = $p }; if ($q -eq 'args')", False),
    ("win-share", "name = $s.Name;", "name =\n $s.Name;", False),
    ("win-reg", "value = '<not read>'", "value = \"$($pw.value)\"", False),
    ("win-iis", "if ($odd.IsMatch($ask))", "Row @{ x = $ask }; if ($odd.IsMatch($ask))", False),
    ("win-iis", "name = $p.name;", "name = $p.name; w = $p.processModel.password;", False),
    ("win-wmi", "'InvalidClass|InvalidNamespace|NotFound'", "''", False),
    ("win-hosts", "'\\A\\s*[^#\\s]'", "'^(\\s*[^#]+)+$'", False),
    ("win-share", "name = $s.Name;", "name = $s.Name; type = 'x';", False),
    ("win-reg", "AppCertDLLs\" $null\n", "AppCertDLLs\" $null if ($true) { $z = 1 }\n", False),
    ("win-volume", "-ErrorAction SilentlyContinue", "-ErrorAction Stop", True),
    ("win-resolve", "    foreach ($r in (Get-DnsClientCache))", "    try {\n    foreach ($r in (Get-DnsClientCache))", False),
    # the filter of a condition asks whether a service runs before a question that would start it
    ("win-volume", "(Name='VSS' OR Name='swprv') AND State='Running'", "ProcessId>0", False),
    ("win-volume", "why = 'service not running' }; return }", "why = 'service not running' } }", False),
    ("win-volume", "-lt 2", "-lt 0", False),
    ("win-changed", "if (Here $p.path)", "if ((Here $p.path) -or $true)", False),
    ("win-changed", "if (Here $p.path) { Walk", "if ($p) { Walk", False),
    ("win-path", "if (-not (Near $path)) { Stop-Step 'refused (not-local)' }", "if ($false) { if (-not (Near $path)) { Stop-Step 'refused (not-local)' } }", False),
    ("win-path", "if (-not (Near $path)) { Stop-Step 'refused (not-local)' }", "try { if (-not (Near $path)) { Stop-Step 'refused (not-local)' } } catch { }", False),
    ("win-path", "function Rights(", "function Near(", False),
    ("win-net", "function One(", "function global:Near(", False),
    ("win-iis", "$x.XmlResolver = $null; $r", "if ($false) { $x.XmlResolver = $null }; $r", False),
    ("win-iis", "Stop-Step 'absent' }\n", "Stop-Step 'absent' } ", False),              # what follows } on its line may be its argument
    ("win-acct", "if (IsDomainController)", "if (IsDomainController | Where-Object { $false })", False),
    ("win-acct", "if (IsDomainController)", "if ($false)", False),
    ("win-defender", "    } else {", "    }\n    if ($false) { }\n    else {", False),
    ("win-defender", "$c = 'MSFT_MpPreference'", "$c = 'Win32_Product'", False),
    ("win-event", "LogName = 'System'; Id = 104", "$z = 1; LogName = 'System'; Id = 104", False),
)


class Gate(Win):
    def setUp(self):
        super().setUp()
        self.runner = kit.load().data[kit.WIN_RUNNER_FILE]
        self.steps = dict(winfix.cut(self.runner)[1])

    def with_step(self, step, text):
        return winfix.runner_change(self.runner, self.runner.replace(self.steps[step].encode(), text.encode(), 1))

    def added(self, step, line):
        text = self.steps[step]
        inside, brace = text.rstrip().rsplit("}", 1)
        self.assertEqual(brace, "")
        return self.with_step(step, inside + "\n    " + line + "\n  }" + text[len(text.rstrip()):])

    def test_the_release_is_read_whole(self):
        before, steps, after = winfix.cut(self.runner)
        self.assertEqual((before + "".join(t for _n, t in steps) + after).encode(), self.runner)
        for name, text in steps:
            winfix.gate(name, text, text, {n.lower() for n in re.findall(r"\$\{?(?:\w+:)?(\w+)", self.runner.decode())})

    def test_a_statement_that_touches_nothing(self):
        for step, line in (row.split(" ", 1) for row in ALLOWED.strip().split("\n")):
            with self.subTest(step=step, line=line):
                self.assertEqual(self.added(step, line)["regions"], [step])

    def test_a_statement_that_may_touch_something(self):
        for step, line in (row.split(" ", 1) for row in REFUSED.strip().split("\n")):
            with self.subTest(step=step, line=line), self.assertRaisesRegex(core.Refused, "field fix may use|does not end"):
                self.added(step, line.replace("\\n", "\n"))

    def test_a_change_of_what_stands_there(self):
        for step, old, new, taken in CHANGES:
            with self.subTest(step=step, new=new):
                text = self.steps[step]
                self.assertEqual(text.count(old), 1)
                if taken:
                    self.assertEqual(self.with_step(step, text.replace(old, new))["regions"], [step])
                else:
                    with self.assertRaisesRegex(core.Refused, "field fix may use"):
                        self.with_step(step, text.replace(old, new))

    def test_a_block_around_what_stands_there(self):
        text = self.steps["win-resolve"]
        line = text.split("\n")[1]
        out = self.with_step("win-resolve", text.replace(line, "    try {\n" + line + "\n    } catch { Write-Error \"$_\" }"))
        self.assertIn(("win-resolve", "catch"), out["quiet"])
        self.with_step("win-resolve", text.replace(line, "    if ($null -ne 1) {\n" + line + "\n    } else { Row @{ kind = 'none' } }"))
        with self.assertRaises(core.Refused):
            self.with_step("win-resolve", text.replace(line, "    if ($null -ne 1) {\n" + line + "\n    } else { ri x }"))

    def test_what_makes_a_fault_silent_is_told(self):
        out = self.added("win-share", "if (-not $s) { return }")
        self.assertEqual({w for _n, w in out["quiet"]}, {"return", "if"})
        text = self.steps["win-changed"]
        self.assertEqual(self.with_step("win-changed", text.replace("$deep 5000", "$deep 2000").replace("'System32\\z'", "'SysWOW64\\z'"))["quiet"],
                         [("win-changed", "a pattern or filter was changed"), ("win-changed", "a limit was lowered")])

    def test_nothing_outside_the_steps(self):
        for old, new in ((b"#region run", b"$z = 1\n#region run"), (b"  function win-clock {", b"  function win-more {\n  }\n  function win-clock {")):
            with self.assertRaisesRegex(core.Refused, "only the inside of the steps"):
                winfix.runner_change(self.runner, self.runner.replace(old, new, 1))
        for bad in (b"\r", b"\xe2\x80\x93", b"\t"):
            with self.assertRaisesRegex(core.Refused, "printable ASCII"):
                winfix.runner_change(self.runner, self.runner + bad)
        for more in ("}\n  $z = 1\n  if ($true) {", "if ($s) {"):
            with self.assertRaises(core.Refused):
                self.added("win-share", more)
        text = self.steps["win-share"]
        for behind in ("\n  $z = 1\n", "\n  ;while (1) { }\n"):
            with self.assertRaises(core.Refused):
                self.with_step("win-share", text.rstrip() + behind)

    def test_the_table(self):
        cols, rows = ["id", "deadline", "cap_kib"], [{"id": "win-a", "deadline": "60", "cap_kib": "64"}]
        self.assertEqual(winfix.table_change(cols, rows, [dict(rows[0], deadline="90")], 300), [("win-a", "deadline", "60", "90")])
        for other in ([dict(rows[0], cap_kib="65")], [dict(rows[0], deadline="301")], [dict(rows[0], deadline="0")], [dict(rows[0], deadline="none")], [], rows + rows):
            with self.assertRaises(core.Refused):
                winfix.table_change(cols, rows, other, 300)


class Whole(WindowsChain):
    """AC-S on Windows: from a step that failed to a package from the corrected kit."""
    test_from_answers_to_tables = test_what_does_not_go_together_is_refused = test_the_thai_papers = None

    def fix(self, cmd, *args, want=0):
        return self.run_script("kitfix.py", cmd, "--workspace", self.dir, *args, want=want)

    def test_from_a_failed_step_to_a_package(self):
        self.ready()
        ident, folder = self.built()
        ticket = grammar.parse_ticket(core.read_bytes(os.path.join(folder, "package", "ticket")))
        core.OS = "windows"
        tree = Win("setUp").bundle(PLAIN, echo={"nonce": ticket["nonce"], "plan": ticket["plan"]}, status={"p-tasks": "failed"})
        name = "b%s-s0" % ticket["nonce"][:8]
        path = os.path.join(self.tmp, name + ".tar.gz")
        core.write_file(path, mk.archive(name, tree))
        self.run_script("receive.py", "expect", "--workspace", self.dir, "--block", stdin="EXPECT %s-s0\nhash %s\nclock %s\nroute read-out\nby Busaba Example\nchannel ssh-copy encrypts yes\n" % (
            ticket["nonce"][:8], core.sha256_bytes(tree["MANIFEST.sha256"]), mk.when(2)))
        self.run_script("receive.py", "ingest", "--workspace", self.dir, path)
        for s in self.load()["stops"]:
            self.audit("stop", "--close", s, "--reason", "not-adversary-activity", "--why", "a test", "--decided-by", "Ekkachai Example", "--by", "Dara Example")
        back = self.load()["packages"][ident]["returned"]["bundle"]
        self.audit("close-visit", "--package", ident, "--moved-off", "yes", "--kit-removed", "yes", "--account-rotated", "yes", "--by", "Dara Example")
        for key, value in (("host-changes:" + back, "no"), ("baseline-kind", "quick")):
            self.tamper(lambda d: d["answers"].setdefault(key, []).append({"value": value, "by": "Dara Example", "at": core.now(), "level": "reported"}), "intake.json")
        self.assertIn("answers a step that failed", self.fix("open", "--step", back + ":pre-ps", want=1))
        self.assertIn("lha-collect.ps1", self.fix("open", "--step", back + ":p-tasks"))
        runner = os.path.join(self.dir, "kitfix", "1", "kit", "lha-collect.ps1")
        good = core.read_bytes(runner)
        old = b"Win32_ShadowCopy -ErrorAction SilentlyContinue"
        self.assertEqual(good.count(old), 1)

        def put(data):
            with open(runner, "wb") as fh:
                fh.write(data)
        put(good.replace(b"  function win-tasks", b"  Remove-Item x\n  function win-tasks", 1))
        self.assertIn("refused", self.fix("diff", "1", "--source", "tool-manual", want=1).lower())
        put(good.replace(old, b"Win32_ShadowCopy -ErrorAction Stop"))
        out = self.fix("diff", "1", "--source", "tool-manual")
        self.assertIn("win-volume", out)
        self.assertIn("runner +1 -1 lines, 0 rows added", out)
        sheet = self.sheet(self.run_script("package.py", "plan", "--workspace", self.dir, "probe", "--kit-fix", "1"))
        ident = re.search(r"build-(p-[0-9a-f]{16})", sheet).group(1)
        self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin=block_of(sheet))
        d, folder = self.load(), os.path.join(self.dir, "02_packages", ident)
        self.assertEqual((d["packages"][ident]["kit_fix"], d["packages"][ident]["draft"]), (1, True))
        self.assertEqual(d["packages"][ident]["kit_sha256"], d["fixes"]["1"]["kit_sha256"])
        self.assertIn("modified kit: DRAFT (field fix 1)", open_text(os.path.join(folder, "card.en.md")))
        self.assertIn("is not a release", open_text(os.path.join(folder, "declaration.en.md")))
        self.assertEqual(core.read_bytes(os.path.join(folder, "package", "kit", "lha-collect.ps1")), good.replace(old, b"Win32_ShadowCopy -ErrorAction Stop"))
        self.assertTrue(os.path.exists(os.path.join(folder, "kitfix", "fix.diff")))


del WindowsChain            # its own tests run in test_windows.py


if __name__ == "__main__":
    unittest.main()
