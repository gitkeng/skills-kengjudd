"""The documents against the scripts: what they name has to exist, and the printed lists are the kit's own."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPTS, ROOT = os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, SCRIPTS)
import lint_kit                          # noqa: E402
import selftest                          # noqa: E402
from lha import core, kit                      # noqa: E402


def text_of(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class Documents(unittest.TestCase):
    def test_selftest(self):
        for name, check in selftest.CHECKS:
            ok, text = check()
            self.assertTrue(ok, "%s: %s" % (name, text))

    def test_the_lists_of_the_kit(self):
        self.assertTrue(text_of("references", "host-linux.md").endswith(lint_kit.lists(kit.load())), "print them again: lint_kit.py --print-lists")
        try:
            core.OS = "windows"
            self.assertTrue(text_of("references", "host-windows.md").endswith(lint_kit.lists(kit.load())), "print them again: lint_kit.py --print-lists --windows")
        finally:
            core.OS = "linux"

    def test_every_command_exists(self):
        """AC-S09: each subcommand and option that a document writes behind a script's name is one of that script."""
        helps = {}

        def help_of(script, *sub):
            if (script,) + sub not in helps:
                p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, script), *sub, "--help"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                helps[(script,) + sub] = p.stdout.decode("utf-8") if p.returncode == 0 else ""
            return helps[(script,) + sub]
        docs = ["SKILL.md"] + [os.path.join("references", n) for n in sorted(os.listdir(os.path.join(ROOT, "references")))]
        bad = []
        for doc in docs:
            text = text_of(doc).replace("\\\n", " ")
            for script, rest in re.findall(r"\b([a-z_]+\.py)((?: +[^\s`|;,)]+)*)", text):
                if script in ("brief.py", "run_all.py", "view.py") or not os.path.isfile(os.path.join(SCRIPTS, script)):
                    if script not in ("brief.py", "run_all.py", "view.py"):
                        bad.append((doc, script))
                    continue
                words = rest.split()
                sub = words[0] if words and re.fullmatch(r"[a-z][a-z-]+", words[0]) else None
                has_subs = "{" in help_of(script).split("\n\n")[0] or "COMMAND" in help_of(script).split("\n\n")[0]
                page = help_of(script, sub) if sub and has_subs else help_of(script)
                if sub and has_subs and not page:
                    bad.append((doc, script, sub))
                bad += [(doc, script, sub, w) for w in re.findall(r"--[a-z][a-z-]+", rest) if page and w not in page]
        self.assertEqual(bad, [])

    def test_size(self):
        self.assertLess(text_of("SKILL.md").count("\n"), 500)
        for n in os.listdir(os.path.join(ROOT, "references")):
            self.assertLess(text_of("references", n).count("\n"), 350, n)


if __name__ == "__main__":
    unittest.main()
