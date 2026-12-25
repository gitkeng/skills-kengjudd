"""The field fix: what may change, what is refused, its sheet, and a package made from it."""
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from helpers_audit import block_of, core                                      # noqa: E402
import kitfix                                                                # noqa: E402
from lha import kit                                                          # noqa: E402
from test_package import Sealed                                              # noqa: E402

KIT = kit.load()
RUNNER, TABLE = KIT.data[kit.RUNNER_FILE], KIT.data["templates.tsv"]


def after(data: bytes, mark: str, line: str) -> bytes:
    text = data.decode("latin-1")
    assert text.count(mark) == 1, mark
    return text.replace(mark, mark + line).encode("latin-1")


def cell(ident, column, value, data=TABLE) -> bytes:
    head, cols, rows = kitfix.table_of(data)
    next(r for r in rows if r["id"] == ident)[column] = value
    return ("\n".join(head + ["\t".join(cols)] + ["\t".join(r[c] for c in cols) for r in rows]) + "\n").encode()


def row(data=TABLE, **cells) -> bytes:
    head, cols, rows = kitfix.table_of(data)
    new = dict(dict.fromkeys(cols, "-"), order=str(len(rows) + 1), id="x-limits", program="prlimit", pattern="--pid 1", deadline="15", exit_ok="0", params="-", privilege="root", serves="16")
    new.update(cells)
    return data + ("\t".join(new[c] for c in cols) + "\n").encode()


class Runner(unittest.TestCase):
    def test_fixed_regions(self):
        for mark in ("#@region start fixed\n", "#@region lookup fixed\n", "#@region timer fixed\n", "#@region wrapper fixed\n", "#@region kitcheck fixed\n"):
            with self.assertRaises(core.Refused):
                kitfix.runner_change(RUNNER, after(RUNNER, mark, "# x\n"))

    def test_marks(self):
        with self.assertRaises(core.Refused):
            kitfix.runner_change(RUNNER, RUNNER.replace(b"#@region pack guard\n", b""))
        with self.assertRaises(core.Refused):
            kitfix.runner_change(RUNNER, RUNNER.replace(b"#@region wrapper fixed", b"#@region wrapper plain"))

    def test_guards_and_plain(self):
        got = kitfix.runner_change(RUNNER, after(RUNNER, "#@region status guard\n", "# a note\n"))
        self.assertEqual((got["guards"], got["status"]), (["status"], True))
        got = kitfix.runner_change(RUNNER, after(RUNNER, "#@region tools plain\n", "find_tool prlimit\n"))
        self.assertEqual((got["regions"], got["guards"]), (["tools"], []))
        got = kitfix.runner_change(RUNNER, after(RUNNER, "#@region steps plain\n", "x_new() { return 0; }\n"))
        self.assertEqual(got["guards"], ["steps"])

    def test_a_removed_check_is_listed(self):
        text = RUNNER.decode("latin-1")
        line = next(ln for ln in text.split("\n#@region steps plain\n")[1].split("\n") if ln.strip().startswith("if ") and text.count(ln) == 1)
        got = kitfix.runner_change(RUNNER, text.replace(line + "\n", "").encode("latin-1"))
        self.assertIn(line, got["checks"])


class Table(unittest.TestCase):
    def test_four_cells(self):
        got, _t = kitfix.table_change(TABLE, cell("who", "deadline", "30"))
        self.assertEqual(got["cells"][0][:2] + got["cells"][0][3:], ("who", "deadline", "30"))
        for column, value in (("program", "w"), ("kill", "term-only"), ("cap_kib", "9999"), ("class", "log"), ("heavy", "yes")):
            with self.assertRaises(core.Refused):
                kitfix.table_change(TABLE, cell("who", column, value))
        for value in ("none", "301", "0"):
            with self.assertRaises(core.Refused):
                kitfix.table_change(TABLE, cell("who", "deadline", value))
        with self.assertRaises(core.Refused):
            kitfix.table_change(TABLE, cell("who", "pattern", "-a /var/run/utmp.other"))

    def test_added_row_takes_the_guarded_values(self):
        got, table = kitfix.table_change(TABLE, row(heavy="no", stages="P Q F G", **{"class": "general"}))
        new = got["rows"][0]
        self.assertEqual((new["heavy"], new["stages"], new["class"], new["content"], new["needs"], new["kill"], new["leaves_host"]),
                         ("yes", "G", "config(C10)", "whole", "c10", "term-kill", "not-known"))
        self.assertIn(b"x-limits", table)
        self.assertEqual(got["programs"], ["prlimit"])

    def test_denied_programs(self):
        for name in ("bash", "python3.11", "nc.traditional", "apt-get", "curl", "rm", "systemctl", "/bin/ls", "../x"):
            with self.assertRaises(core.Refused):
                kitfix.table_change(TABLE, row(program=name))
        with self.assertRaises(core.Refused):
            kitfix.table_change(TABLE, row(pattern="/etc/other"))


class Whole(Sealed):
    def fix(self, cmd, *args, want=0):
        return self.run_script("kitfix.py", cmd, "--workspace", self.dir, *args, want=want)

    def opened(self):
        self.ready()
        ident = self.build(self.plan("probe"))
        self.bundle_back(ident, status={"pre-who": "failed"})
        for s in self.load()["stops"]:
            self.audit("stop", "--close", s, "--reason", "not-adversary-activity", "--why", "a test", "--decided-by", "Ekkachai Example", "--by", "Dara Example")
        bundle = self.load()["packages"][ident]["returned"]["bundle"]
        self.assertIn("answers a step that failed", self.fix("open", "--step", bundle + ":pre-ps", want=1))
        self.fix("open", "--step", bundle + ":pre-who")
        return os.path.join(self.dir, "kitfix", "1", "kit")

    def put(self, folder, name, data):
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(data)

    def test_from_a_failed_step_to_a_package(self):
        """AC-S: the sheet shows the whole change; the answer to the first package covers it; the modified kit is DRAFT and needs a probe of its own."""
        folder = self.opened()
        self.assertIn("--source names", self.fix("diff", "1", want=1))
        self.assertIn("nothing was changed", self.fix("diff", "1", "--source", "annex", want=1))
        with open(os.path.join(folder, "templates.tsv"), "rb") as fh:
            table = fh.read()
        self.put(folder, "templates.tsv", cell("who", "deadline", "30", table))
        self.put(folder, "extra", b"x")
        self.assertIn("that no script writes", self.fix("diff", "1", "--source", "annex", want=1))
        os.unlink(os.path.join(folder, "extra"))
        self.assertIn("K39", self.fix("diff", "1", "--source", "tool-manual", want=1))      # the table and the runner say the same
        line = next(ln for ln in RUNNER.decode("latin-1").split("\n") if re.match(r"    who\) ", ln))
        self.put(folder, "lha-collect.sh", RUNNER.replace(line.encode("latin-1"), re.sub(r'"\$ID" \d+ ', '"$ID" 30 ', line).encode("latin-1")))
        out = self.fix("diff", "1", "--source", "tool-manual")
        self.assertIn("+ 30", out)
        self.assertIn("has its sheet", self.fix("diff", "1", "--source", "annex", want=1))
        self.assertIn("no field fix 2", self.plan("probe", "--kit-fix", "2", want=1))
        printed = self.plan("probe", "--kit-fix", "1")
        self.assertIn("field fix 1", printed)
        self.assertIn("fix.sheet.txt", printed)
        sheet = self.sheet(printed)
        ident = re.search(r"build-(p-[0-9a-f]{16})", sheet).group(1)
        block = block_of(sheet)
        path = os.path.join(self.dir, "kitfix", "1", "fix.sheet.txt")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        os.chmod(path, 0o600)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text.replace("+ 30", "+ 31"))
        self.assertIn("was changed after it was written", self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin=block, want=1))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.run_script("package.py", "build", "--workspace", self.dir, ident, stdin=block)
        d = self.load()
        self.assertEqual((d["packages"][ident]["kit_fix"], d["packages"][ident]["draft"]), (1, True))
        self.assertEqual(d["packages"][ident]["kit_sha256"], d["fixes"]["1"]["kit_sha256"])
        self.assertIn("modified kit: DRAFT (field fix 1)", self.read(ident, "card.en.md"))
        self.assertIn("is not a release", self.read(ident, "declaration.en.md"))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "02_packages", ident, "kitfix", "fix.diff")))
        self.put(folder, "templates.tsv", cell("who", "deadline", "31", table))
        self.assertIn("not the ones its sheet describes", self.run_script(
            "package.py", "preview", "--workspace", self.dir, ident, want=1))


if __name__ == "__main__":
    unittest.main()
