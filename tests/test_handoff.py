"""The review page holds to Fermata's handoff protocol, version 2
(its published contract: https://app.fermatissimo.com/handoff/v2.json).

The contract is Fermata's, published with the app at https://app.fermatissimo.com/handoff/v2.json,
the same file Fermata's own tests hold handoff.js to; nothing of it is copied here. While a change
to it is not yet deployed, HANDOFF_CONTRACT names another copy (a path or an address).
Run: python -m unittest discover tests (node runs the page's own fitting code; without node those
tests are skipped)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "plugins", "scan-to-score", "skills", "scan-to-score", "scripts")
sys.path.insert(0, SCRIPTS)
import review_server  # noqa: E402

CONTRACT_AT = os.environ.get("HANDOFF_CONTRACT") or "https://app.fermatissimo.com/handoff/v2.json"


def contract():
    if re.match(r"https?://", CONTRACT_AT):
        # (the host's bot check refuses urllib's default User-Agent)
        req = urllib.request.Request(CONTRACT_AT, headers={"User-Agent": "fermata-skills-tests"})
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode("utf-8")
    else:
        with open(CONTRACT_AT, encoding="utf-8") as f:
            text = f.read()
    try:
        c = json.loads(text)
    except ValueError:
        c = None
    # (the host answers an address it has no file for with the app's page)
    if not isinstance(c, dict) or c.get("protocol") != "fermata-handoff" or c.get("version") != 2:
        raise SystemExit(f"no handoff contract at {CONTRACT_AT}")
    return c


CONTRACT = contract()
TEXT = CONTRACT["text"]


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def a_piece(questions):
    """A transcription folder as the skill leaves it, with no scan (review_of goes on without one)."""
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "questions"))
    write(os.path.join(d, "score.fmn"), "title: An die Musik / D 547 *op.88*\n")
    write(os.path.join(d, "questions", "questions.json"), json.dumps(questions))
    write(os.path.join(d, "answers.json"), json.dumps({"answers": {questions[0]["id"]: {"answer": "grace", "note": ""}}}))
    return d


QUESTION = {
    "id": "q-24-grace", "kind": "grace", "bar": "24", "part": "P1", "system": 4,
    "ask": "Is the small note before the downbeat a grace note?", "why": "homr reads a grace note; Claude reads a sixteenth.",
    "image": "q-24-grace.png",
    "options": [{"key": "reading", "label": "As read"}, {"key": "grace", "label": "A grace note", "patch": "..."},
                {"key": "other", "label": "Something else"}],
    "bands": [{"y": 812, "half": 21.5, "colour": "red"}],
}


class Handoff(unittest.TestCase):
    def test_the_page_sends_the_contracts_messages(self):
        page = review_server.PAGE
        self.assertIn('type: "fermata-handoff", version: %d' % CONTRACT["version"], page)
        for t in CONTRACT["page_to_app"]:
            self.assertIn(f'type: "{t}"', page, t)
        for t in CONTRACT["app_to_page"]:
            if t != "fermata-review":
                self.assertIn(f'"{t}"', page, t)

    def test_the_file_name_is_one_the_app_takes(self):
        name = re.compile(CONTRACT["name"])
        for title in ["An die Musik", "Ständchen / D 957 *op.4*", "..", "", "x" * 300, "../../etc", "Je veux (1872)"]:
            got = review_server.file_name(title)
            self.assertRegex(got, name, title)
            self.assertNotIn("..", got, title)

    def test_the_review_keeps_within_the_contract(self):
        d = a_piece([QUESTION])
        try:
            r = review_server.review_of(d)
        finally:
            shutil.rmtree(d)
        self.assertEqual(r["version"], CONTRACT["review"])
        self.assertLessEqual(len(r["title"]), TEXT["title"])
        self.assertLessEqual(len(r["questions"]), CONTRACT["max_questions"])
        self.assertLessEqual(len(r["scan"]["pages"]), CONTRACT["max_pages"])
        example = CONTRACT["example"]["review"]["questions"][0]
        for q in r["questions"]:
            self.assertRegex(q["id"], CONTRACT["question_id"])
            self.assertEqual(set(example) - set(q), set(), "a field the contract's example has")
            for k in ("kind", "bar", "part", "ask", "why"):
                self.assertIsInstance(q[k], str, k)
                self.assertLessEqual(len(q[k]), TEXT[k], k)
            self.assertIsInstance(q["system"], int)
            self.assertLessEqual(len(q["options"]), CONTRACT["max_options"])
            for o in q["options"]:
                self.assertLessEqual(len(o["key"]), TEXT["option_key"])
                self.assertLessEqual(len(o["label"]), TEXT["option_label"])
                self.assertIsInstance(o["applies_itself"], bool)
            self.assertLessEqual(len(q["bands"]), CONTRACT["max_bands"])
            for b in q["bands"]:
                self.assertIn(b["colour"], ("red", "blue"))
        self.assertEqual([o["applies_itself"] for o in r["questions"][0]["options"]], [True, True, False])
        for qid, a in r["answers"].items():
            self.assertLessEqual(len(a["answer"]), TEXT["answer"])
        json.dumps(r)  # what the page fetches as review.json


    def test_the_page_fits_what_it_sends_to_the_app_it_meets(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("no node to run the page's code with")
        page = review_server.PAGE
        fit = page[page.index("// fit:begin"):page.index("// fit:end")]
        keys = ("origin", "name", "max_bytes", "max_questions", "max_pages", "max_page_bytes", "question_id",
                "max_options", "max_bands", "text")
        ready = {"type": "fermata-handoff-ready", "version": CONTRACT["version"], "review": CONTRACT["review"],
                 "limits": {k: CONTRACT[k] for k in keys}}
        review = {"questions": [{"id": "q-1"}, {"id": "q-2"}]}
        cases = {
            "fits": [ready, "An die Musik.musicxml", 1000, review, [5000, 6000]],
            "an older app": [{"type": "fermata-handoff-ready", "review": 2}, "An die Musik.musicxml", 1000, review, [5000]],
            "another version": [{**ready, "version": 3}, "An die Musik.musicxml", 1000, review, [5000]],
            "no version said and no review read": [{"type": "fermata-handoff-ready"}, "a.musicxml", 1000, review, [5000]],
            "a score too large": [ready, "a.musicxml", CONTRACT["max_bytes"] + 1, review, [5000]],
            "a name refused": [ready, "../a.musicxml", 1000, review, [5000]],
            "another review version": [{**ready, "review": 3}, "a.musicxml", 1000, review, [5000]],
            "too many pages": [ready, "a.musicxml", 1000, review, [10] * (CONTRACT["max_pages"] + 1)],
            "a page too large": [ready, "a.musicxml", 1000, review, [CONTRACT["max_page_bytes"] + 1]],
            "too many questions": [ready, "a.musicxml", 1000, {"questions": [{"id": f"q{i}"} for i in range(CONTRACT["max_questions"] + 1)]}, [10]],
            "an id refused": [ready, "a.musicxml", 1000, {"questions": [{"id": "bad id"}]}, [10]],
        }
        script = "\n".join([fit, "const cases = " + json.dumps(cases) + ";",
                            "const out = {}; for (const [k, a] of Object.entries(cases)) out[k] = fitHandoff(...a);",
                            "console.log(JSON.stringify(out));"])
        r = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        want = {
            "fits": (True, True), "an older app": (True, True), "another version": (False, False),
            "no version said and no review read": (True, False), "a score too large": (False, False),
            "a name refused": (False, False), "another review version": (True, False), "too many pages": (True, False),
            "a page too large": (True, False), "too many questions": (True, False), "an id refused": (True, False),
        }
        for k, (send, with_review) in want.items():
            self.assertEqual((got[k]["send"], got[k]["review"]), (send, with_review), k)

    def test_the_page_sends_the_version_and_reads_the_refusals_reason(self):
        page = review_server.PAGE
        self.assertIn("handOver(m)", page)
        self.assertIn("m.reason", page)


if __name__ == "__main__":
    unittest.main()
