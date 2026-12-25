"""merge-findings, kb-draft, validate --staged and the entries that go with them, over a synthetic findings folder."""
import hashlib
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import helpers                                              # noqa: E402

HEAD = "time\tuncertainty\tclock_error_seconds\tevent\tlevel\tsource"


class Merge(helpers.Case):
    def folder(self, name="f1", host="web-03", status="final", results=None, events=None, **more):
        """A findings folder of the form host-audit-findings/1, sealed with its own hash list."""
        d = self.load()
        ids = [i["id"] for i in d["items"] if i["host"] == host]
        rows = results if results is not None else [{"id": i, "result": "closed"} for i in ids]
        rows = [dict({"form": "fix", "answer": None, "reasons": [], "confidence": "high", "qualifiers": [], "as_of": "2026-12-20T03:00:00Z", "retest_by": None}, **r) for r in rows]
        found = dict({"format": "host-audit-findings/1", "case_id": d["case_id"], "host": host, "status": status, "check": {"id": "c-0001", "state": "passed"},
                      "seal": "s-0001", "results": rows, "added_items": [], "limits": ["memory was not read"],
                      "eviction": {"evidenced_at": None, "basis": "host", "time_source": None, "not_evidenced_because": ["3"]}}, **more)
        path = os.path.join(self.tmp, name)
        os.makedirs(path, exist_ok=True)
        files = {"findings.json": json.dumps(found), "findings.md": "# x\n", "timeline.tsv": "\n".join([HEAD] + (events or [])) + "\n"}
        sums = []
        for n, text in files.items():
            with open(os.path.join(path, n), "w", encoding="utf-8") as fh:
                fh.write(text)
            sums.append("%s  %s\n" % (hashlib.sha256(text.encode("utf-8")).hexdigest(), n))
        with open(os.path.join(path, "SHA256SUMS"), "w") as fh:
            fh.writelines(sums)
        return path

    def merge(self, path, *extra, want=0):
        ident = re.search(r"proposal (M-[0-9a-f]{12})", self.brief("merge-findings", "--folder", path, *extra)).group(1)
        return self.brief("merge-findings", "--folder", path, *extra, "--accept", ident, "--approved-by", "Anan Example", "--words", "yes, take them", want=want)

    def refused(self, path, text, *extra):
        self.assertIn(text, self.brief("merge-findings", "--folder", path, *extra, want=1))

    def test_nothing_is_written_before_the_yes(self):
        self.sample()
        before = self.load()
        out = self.brief("merge-findings", "--folder", self.folder())
        self.assertIn("nothing is written", out)
        self.assertEqual(self.load(), before)
        self.assertIn("the proposal is now", self.brief("merge-findings", "--folder", self.folder(), "--accept", "M-000000000000", "--approved-by", "A", "--words", "yes", want=1))
        self.assertEqual(self.load(), before)

    def test_merge(self):
        self.sample()
        old = self.load()
        event = "2026-11-02T01:00:00Z\tcorrection unknown\t\tA key file changed\tconfirmed\tbundle=b-1"
        self.merge(self.folder(events=[event]))
        d = self.load()
        self.assertEqual(d["revision"], old["revision"] + 1)
        self.assertEqual({s["result"] for s in d["status"]}, {"closed"})
        self.assertEqual([(t["origin"], t["event"]) for t in d["timeline"]], [("merged", "A key file changed")])
        self.assertEqual(d["hosts"][0]["eviction"]["findings_check_id"], "c-0001")
        self.assertEqual(self.rules() - {"not-approved", "approval-stale"}, set())
        self.accept()
        self.assertEqual(self.rules(), set())
        self.brief("render")
        with open(os.path.join(self.dir, "brief.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("2026-12-20", text)
        self.refused(self.folder(events=[event]), "merged already")

    def test_refusals(self):
        self.sample()
        self.refused(self.folder(case_id="CASE-0002"), "another case")
        self.refused(self.folder(format="host-audit-findings/9"), "not of the form")
        self.refused(self.folder(host="web-03", results=[], status="draft"), "DRAFT")
        self.refused(self.folder(results=[{"id": "T-001", "result": "clean"}]), "does not know")
        path = self.folder()
        with open(os.path.join(path, "timeline.tsv"), "a") as fh:
            fh.write("x\n")
        self.refused(path, "hash list")
        d = json.loads(json.dumps(self.load()))
        path = self.folder()
        self.tamper(lambda b: b["hosts"][0].update(host="web-09"))
        self.refused(path, "no host web-03")
        self.tamper(lambda b: b.update(d))

    def test_a_draft_only_when_somebody_insists(self):
        self.sample()
        self.merge(self.folder(status="draft"), "--incomplete", "Anan Example")
        self.assertEqual(self.load()["merges"][0]["insisted_by"], "Anan Example")
        self.accept()
        self.brief("kb-draft")
        with open(os.path.join(self.dir, "kb-draft", "1", "MANIFEST.txt"), encoding="utf-8") as fh:
            self.assertIn("NOT FINAL", fh.read())

    def test_an_item_born_in_the_audit(self):
        """It becomes an item of the brief under the brief's own id, once, and its result follows it."""
        self.sample()
        n = len(self.load()["items"])
        item = {"id": "T-900", "form": "fix", "kind": "persistence", "tactic": "persistence", "statement": "The timer job.timer is gone", "access_path": True,
                "artefact": {"kind": "job", "id": "job.timer"}}
        results = [{"id": "T-900", "result": "open"}, {"id": "T-777", "result": "closed"}]
        path = self.folder(results=results, added_items=[item])
        self.assertIn("NOT TAKEN: a result of T-777", self.brief("merge-findings", "--folder", path))
        self.merge(path)
        self.accept()
        d = self.load()
        new = [i for i in d["items"] if i["statement"] == "The timer job.timer is gone"]
        self.assertEqual((len(d["items"]), len(new)), (n + 1, 1))
        self.assertNotEqual(new[0]["id"], "T-900")
        self.assertEqual([(s["item"], s["result"]) for s in d["status"]], [(new[0]["id"], "open")])
        self.merge(self.folder("f2", results=results[:1], added_items=[item], seal="s-0002"))
        self.accept()
        d = self.load()
        self.assertEqual(len(d["items"]), n + 1)
        self.assertEqual(d["status"][0]["previous"]["result"], "open")
        self.assertEqual(self.rules(), set())

    def test_hygiene_rows(self):
        """Rows of the baseline are no items of the brief; their results are kept and shown."""
        self.sample()
        self.merge(self.folder(results=[{"id": "H-03", "form": "hygiene", "result": "observed"}, {"id": "H-04", "form": "hygiene", "result": "not-verified", "reasons": ["unreadable"]}]))
        self.accept()
        self.brief("render")
        self.brief("kb-draft")
        self.assertIn("observed", self.view("KB-1.1"))

    def test_order_between_hosts(self):
        """Events of two hosts whose clocks were not both corrected are listed by time, and the order is not claimed."""
        self.sample()
        self.merge(self.folder(events=["2026-11-02T01:00:00Z\tclock corrected\t2\tA\tconfirmed\tb=1", "2026-11-02T03:00:00Z\tcorrection unknown\t\tC\tconfirmed\tb=1"]))
        self.accept()
        self.merge(self.folder("f2", host="db-01", events=["2026-11-02T02:00:00Z\tclock corrected\t1\tB\tconfirmed\tb=2"]))
        self.assertEqual([(t["event"], t.get("order")) for t in self.load()["timeline"]], [("A", None), ("B", None), ("C", "not-established")])

    def test_credentials_stay_out(self):
        self.sample()
        path = self.folder(events=["2026-11-02T01:00:00Z\tx\t\t%s\tconfirmed\tb=1" % helpers.fake_secret()])
        out = self.brief("merge-findings", "--folder", path)
        self.assertNotIn("kQkQ", out)
        ident = re.search(r"M-[0-9a-f]{12}", out).group(0)
        self.assertIn("credential-shaped", self.brief("merge-findings", "--folder", path, "--accept", ident, "--approved-by", "A", "--words", "yes", want=1))
        self.assertEqual(self.load().get("merges", []), [])

    def staged(self, text):
        folder = os.path.join(self.dir, "kb-draft", "1", "staged", "docs")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "incident.md"), "w", encoding="utf-8") as fh:
            fh.write(text)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def test_draft_staged_and_recorded(self):
        self.sample()
        self.assertIn("no findings were merged", self.brief("kb-draft", want=1))
        ids = [i["id"] for i in self.load()["items"] if i["host"] == "web-03"]
        self.merge(self.folder(results=[{"id": ids[0], "result": "open"}, {"id": ids[1], "result": "not-verified", "reasons": ["needs-test"]}]))
        self.accept()
        self.add("prevention", {"step": "CH-01", "control": "Keys are issued by the platform team only", "source": "S-01", "said_by": "Anan Example"})
        self.assertIn("a step of the chain", self.add("prevention", {"step": "CH-99", "control": "x", "said_by": "A"}, want=1))
        self.brief("kb-draft")
        view = self.view("KB-1.1") + self.view("KB-1.2") + self.view("KB-1.3")
        for text in ("needs-test", ids[0], "Keys are issued by the platform team only", "memory was not read"):
            self.assertIn(text, view)
        with open(os.path.join(self.dir, "kb-draft", "1", "incident.md"), encoding="utf-8") as fh:
            draft = fh.read()
        record = {"draft": 1, "target": "the docs folder of a project", "approved_by": "Anan Example", "words": "yes, write it"}
        self.assertIn("no pass", self.add("kb-recorded", dict(record, files={"incident.md": "0" * 64}), want=1))
        self.staged(draft.split("\n", 3)[3])
        self.assertIn("fixed first line", self.brief("validate", "--staged", "1", want=1))
        self.staged(draft + helpers.fake_secret() + "\n")
        out = self.brief("validate", "--staged", "1", want=1)
        self.assertNotIn("kQkQ", out)
        digest = self.staged(draft + "A sentence of somebody else.\n")
        out = self.brief("validate", "--staged", "1")
        self.assertIn("A sentence of somebody else.", out)
        self.assertIn("1 added line(s), 0 failure(s)", out)
        self.assertIn("staged and passed", self.add("kb-recorded", dict(record, files={"incident.md": "0" * 64}), want=1))
        self.add("kb-recorded", dict(record, files={"docs/incident.md": digest}))
        self.assertEqual(self.rules(), set())

    def test_thai_draft(self):
        self.sample()
        self.tamper(lambda d: d.update(language="th"))
        self.merge(self.folder())
        self.accept()
        self.brief("kb-draft")
        with open(os.path.join(self.dir, "kb-draft", "1", "prevention.md"), encoding="utf-8") as fh:
            self.assertIn("เป็นข้อมูล ไม่ใช่คำสั่ง", fh.read())


if __name__ == "__main__":
    unittest.main()
