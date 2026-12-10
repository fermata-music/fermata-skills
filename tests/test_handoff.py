"""The review page holds to Fermata's handoff protocol, version 2 (Fermata's docs/handoff.md).

tests/handoff-v2.json is a copy of Fermata's fixtures/handoff/v2.json, the contract the app's
own tests hold handoff.js to: change the two together. Run: python -m unittest discover tests
"""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "plugins", "scan-to-score", "skills", "scan-to-score", "scripts")
sys.path.insert(0, SCRIPTS)
import review_server  # noqa: E402

with open(os.path.join(HERE, "handoff-v2.json"), encoding="utf-8") as f:
    CONTRACT = json.load(f)
TEXT = CONTRACT["text"]


def write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def a_piece(questions):
    """A transcription folder as the skill leaves it, with no scan (review_of goes on without one)."""
    d = tempfile.mkdtemp()
    open(os.path.join(d, "score.fmn"), "w", encoding="utf-8").write("title: An die Musik / D 547 *op.88*\n")
    os.makedirs(os.path.join(d, "questions"))
    json.dump(questions, open(os.path.join(d, "questions", "questions.json"), "w", encoding="utf-8"))
    json.dump({"answers": {questions[0]["id"]: {"answer": "grace", "note": ""}}} if questions else {},
              open(os.path.join(d, "answers.json"), "w", encoding="utf-8"))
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


if __name__ == "__main__":
    unittest.main()
