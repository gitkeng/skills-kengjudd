#!/usr/bin/env python3
"""Tests of validate_output.py. Standard library only: python3 scripts/test_validate_output.py"""

import datetime as dt
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPT = HERE / "validate_output.py"
VERSION = re.search(r'^  version: "([^"]+)"', (SKILL / "SKILL.md").read_text(encoding="utf-8"), re.M).group(1)
NOW = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
START, END = "<!-- init-project:start -->", "<!-- init-project:end -->"


def run(*args):
    r = subprocess.run([sys.executable, "-B", str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def concept(**over):
    fm = {"type": "Reference", "title": "T", "description": "D", "tags": "[init-project]",
          "sources": "\n  - resource: https://example.com/x",
          "generated": f'{{ by: "a/b", at: "{NOW}" }}', "status": "stable"}
    fm.update(over)
    return "---\n" + "".join(f"{k}: {v}\n".replace(": \n", ":\n") for k, v in fm.items() if v is not None) + "---\n\n# T\n"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.kb = self.root / "kb"
        self.plan = ["AGENTS.md | new", "CLAUDE.md | new", "kb/c.md | new"]
        rules = (SKILL / "assets" / "agents-md-template.md").read_text(encoding="utf-8")
        rules = re.search(r"^## Working rules\n.*?(?=\n<!-- karpathy:start)", rules, re.S | re.M).group(0)
        self.write("AGENTS.md", f"# AGENTS.md\n\n{START}\n{rules}\n{END}\n")
        self.write("CLAUDE.md", f"{START}\n@AGENTS.md\n{END}\n")
        self.index()
        self.write("kb/log.md", "# Log\n\n## 2026-12-30\n\n- init-project: run 1, skill 1.5.0, seeded c\n")
        self.write("kb/c.md", concept())
        self.record()

    def write(self, name, text):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def index(self, version='okf_version: "0.3"\n', bullets="* [T](c.md) - d\n"):
        self.write("kb/index.md", f"---\n{version}title: x\n---\n\n# X\n\n{START}\n{bullets}{END}\n")

    def record(self, plan=None, **over):
        keys = {"init_project_version": f'"{VERSION}"', "init_project_run_number": "1",
                "init_project_started": f'"{NOW}"', "init_project_completed": f'"{NOW}"',
                "init_project_status": "complete", "init_project_phase": "6", "init_project_web": "shell",
                "init_project_root": '"the repository root"', "init_project_agents": "[claude-code]",
                "init_project_task_types": "[coding]", "init_project_kb": "kb", "init_project_language": "th",
                "init_project_karpathy": "excluded",
                "init_project_write_plan": "".join(f'\n  - "{p} | absent | delete"' for p in plan or self.plan),
                "init_project_answers": '\n  - "identity/name | ชื่อ: \\"ทดสอบ\\" | x | "'}
        keys.update(over)
        self.write("kb/init-project-run.md", concept(type="Decision", **keys))

    def check(self, *extra, plan=True):
        args = [self.root, "--kb", "kb", *extra]
        return run(*args, *(["--plan", self.kb / "init-project-run.md"] if plan else []))

    def ok(self, *extra, **kw):
        code, out, err = self.check(*extra, **kw)
        self.assertEqual((code, out), (0, ""), err)
        return err

    def bad(self, needle, *extra, **kw):
        code, out, err = self.check(*extra, **kw)
        self.assertNotIn("Traceback", err)
        self.assertEqual(code, 1, err)
        self.assertIn(needle, out)


class Good(Case):
    def test_good_output(self):
        self.assertEqual(self.ok(), "")
        self.ok(plan=False)

    def test_crlf(self):
        for p in self.root.rglob("*.md"):
            p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
        self.ok()

    def test_yaml_forms(self):
        for over in ({"sources": "\n- { resource: https://example.com, title: \"a, b: c\" }"},
                     {"type": "Reference # why"}, {"tags": "\n- a\n- b"}, {"stale_after": "2027-01-01"},
                     {"generated": f"\n  by: a/b\n  at: {NOW}"},
                     {"verified": f'{{ by: "human:x, y", at: "{NOW}" }}'}):
            with self.subTest(over):
                self.write("kb/c.md", concept(**over))
                self.ok()

    def test_paths(self):
        self.write("my doc.md", "x")
        for res in ("../my%20doc.md", "/log.md#top", "../CLAUDE.md", "urn:isbn:1", "the repo tree, seen 2026-12-30"):
            with self.subTest(res):
                self.write("kb/c.md", concept(sources=f'\n  - resource: "{res}"'))
                self.ok()

    def test_code_is_not_a_placeholder(self):
        self.write("kb/c.md", concept() + "\n`cp <path> .`\n\n```html\n<title>x</title>\nnpm run <dev>\n```\n")
        self.index(bullets="* [T](c.md) - `List<T>`, see <https://e.com>\n")
        self.ok()


class Bad(Case):
    def test_concepts(self):
        tech = {"tags": "[technology]", "stale_after": '"2027-01-01T00:00:00Z"'}
        for needle, over in (
                ("not in vocabulary", {"type": "Nope"}), ("not in vocabulary", {"type": "\n  - Reference"}),
                ("not valid YAML", {"title": "Next.js: the framework"}), ("not valid YAML", {"title": "@scope/x"}),
                ("not valid YAML", {"title": "issue #12"}), ("duplicate key", {"title": "a\ntitle: b"}),
                ("outside parser subset", {"x": "&anchor a"}), ("status", {"status": "\n  - draft"}),
                ("generated.at", {"generated": '{ by: a, at: "2026-13-01T00:00:00Z" }'}),
                ("generated.at", {"generated": '{ by: a, at: "2026-12-01T00:00:00+0700" }'}),
                ("does not resolve", {"sources": "\n  - resource: ../nope.md"}),
                ("without status: deprecated", {"superseded_by": "/log.md"}),
                ("superseded_by does not resolve", {"status": "deprecated", "superseded_by": "x.md"}),
                ("without verified", tech), ("verified entry", dict(tech, verified="yes")),
                ("placeholder survived", {"title": '"<Title>"'})):
            with self.subTest(over):
                self.write("kb/c.md", concept(**over))
                self.bad(needle)

    def test_nothing_checked_is_not_a_pass(self):
        self.assertEqual(run(self.root, "--kb", "kbb")[0], 2)
        self.record(plan=self.plan + ["kb/zzz.md | new"])
        self.bad("not on disk")
        self.write("kb/c.md", concept(type="Nope"))
        self.record(plan=["./kb/c.md | new"])
        self.bad("not in vocabulary")

    def test_subdirectories_and_reserved_files(self):
        self.write("kb/d/x.md", concept(type="Nope"))
        self.bad("not in vocabulary", plan=False)
        self.write("kb/d/x.md", concept())
        self.write("kb/d/index.md", "---\nokf_version: \"0.3\"\n---\n")
        self.bad("C10")
        (self.kb / "d" / "index.md").unlink()
        self.write("kb/log.md", "---\ntype: Log\n---\n\n## yesterday\n")
        self.bad("log.md has no frontmatter")
        self.write("kb/log.md", "# Log\n\n## Notes\n\n## 2026-12-01\n")
        self.assertIn("not YYYY-MM-DD", self.ok())

    def test_index(self):
        for v in ("", "okf_version: 0.3\n", 'okf_version: "banana"\n'):
            self.index(version=v)
            self.bad("okf_version")
        self.index(bullets="* [T](c.md) - <description>\n* [U](gone.md) - d\n")
        self.bad("placeholder survived")
        self.bad("bullet target missing")

    def test_adopted_vocabulary(self):
        self.record(init_project_type_vocabulary='\n  Spec Summary: "API Spec"')
        self.write("kb/c.md", concept(type="API Spec"))
        self.ok()
        self.record(init_project_type_vocabulary="{ a: [x] }")
        self.bad("not in vocabulary")

    def test_record_keeps_user_text(self):
        self.record(init_project_confirmed_commands='\n  - "test | pytest <path> -k <test>"')
        self.ok()

    def test_record(self):
        self.record(init_project_run_number="\n  - 1")
        self.bad("not an integer")

    def test_context_files(self):
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.write("AGENTS.md", text.replace(START, START + "\n<!-- One bullet\n     per agent -->"))
        self.bad("comment other than the markers")
        self.write("AGENTS.md", text)
        self.write("CLAUDE.md", f"{START}\n@\n{END}\n")
        self.bad("import target missing")


class Scope(Case):
    def test_user_content_is_left_alone(self):
        text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
        self.write("AGENTS.md", f"<!-- prettier-ignore -->\nMarkers look like `{START}`.\n\n" + text)
        self.write("kb/README.md", "no frontmatter\n")
        self.write("kb/.hidden/x.md", "---\nbroken: a: b\n---\n")
        self.ok()
        self.assertIn("not a concept", self.ok(plan=False))

    def test_skip_row_and_phase_kb(self):
        self.write("CLAUDE.md", "mine\n")
        self.bad("unmarked")
        self.ok("--phase", "kb")
        self.record(plan=["AGENTS.md | new", "CLAUDE.md | skip", "kb/c.md | new"])
        self.ok()

    def test_old_verification_only_warns(self):
        self.write("kb/c.md", concept(verified='\n  - { by: a/b, at: "2026-01-01T00:00:00Z" }'))
        self.assertIn("unverified", self.ok())


class Upgrade(Case):
    """What the releases before 1.5.0 wrote must be recognised, readable and flagged."""

    def test_detect(self):
        self.index(version='okf_version: "0.2"\n')
        self.record(init_project_version='"1.4.0"')
        _, out, _ = run("--detect", self.root)
        self.assertIn("state: re-run", out)
        self.assertIn("OKF 0.2, older than this skill's 0.3: migration owed", out)
        self.assertIn("migration owed", self.ok())

    def test_detect_states(self):
        for over, state in (({"init_project_version": '"9.0.0-rc1"'}, "newer output"),
                            ({"init_project_status": "in-progress"}, "half-finished"),
                            ({"init_project_version": "\n  - x"}, "re-run"), ({"title": "Run record: answers"}, "re-run"),
                            ({"x": "&a b", "init_project_status": "in-progress"}, "half-finished")):
            with self.subTest(over):
                self.record(**over)
                code, out, err = run("--detect", self.root)
                self.assertEqual(code, 0, err)
                self.assertIn(f"state: {state}", out)

    def test_detect_without_version_or_newer(self):
        self.index(version="")
        self.assertIn("version not declared, older", run("--detect", self.root)[1])
        for v in ('"9.1"', "9.1"):
            self.index(version=f"okf_version: {v}\n")
            self.assertIn("never downgrade", run("--detect", self.root)[1])

    def test_migrated_user_concept_is_not_held_to_our_rules(self):
        self.record(plan=self.plan[:2] + ["kb/c.md | update"])
        self.write("kb/c.md", concept(type="Runbook", tags="[ops]", generated=None))
        self.ok()
        self.write("kb/c.md", concept(type="Runbook", tags="[ops]", title="a: b"))
        self.bad("not valid YAML")

    def test_updated_concept_of_ours_must_be_readable(self):
        self.record(plan=self.plan[:2] + ["kb/c.md | update"])
        for tags, check in (("[init-project]", self.bad), ("\n  - init-project", self.bad)):
            self.write("kb/c.md", concept(tags=tags, description="one\n  two"))
            check("outside parser subset")
        self.write("kb/c.md", concept(tags="[ops]", description="one\n  two"))
        self.assertIn("skipped", self.ok())

    def test_lapsed_verification_is_counted_everywhere(self):
        old = 'x\n  - { by: a/b, at: "2026-01-01T00:00:00Z" }'[1:]
        self.write("kb/other.md", concept(verified=old, generated='{ by: a/b, at: "2026-02-01T00:00:00Z" }'))
        for plan in (True, False):
            self.assertIn("other.md", self.ok(plan=plan))

    def test_self_gate(self):
        code, out, err = run("--self")
        self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
