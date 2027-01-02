"""The thirteen pairs of answers of issue #1720: a scan that reads no sentence is silent about none of them."""

import json
import unittest

from tables import Case, answer, run, said, text

PAIRS = [
    ("Done.", "Failed."),
    ('{"message": "Access denied for user"}', '{"message": "Access granted for user"}'),
    ("Took 17 ms in module X.", "Took 17 ms in module Y."),
    ("Shift x-3 units.", "Shift x+3 units."),
    ("Task ET-123 done.", "Task ET 123 done."),
    ("    a\n    b", "    a\n    c"),
    ('{"warnings": ["Done"]}', '{"warnings": ["Failed"]}'),
    ("Created 2026-03-04.", "Created 2026/03/04."),
    ("\u2022 a\n\u2022 b", "\u2022 a\n\u2022 c"),
    ("Objects\n=======\n\n| Name | Kind |\n| --- | --- |\n| Goods | Catalog |", "Items\n=====\n\n| Name | Kind |\n| --- | --- |\n| Goods | Catalog |"),
    ("Object \u201cFoo\u201d missing", "Object \u201cBar\u201d missing"),
    ("- -5 **ms**", "- 5 **ms**"),
    ('{"source": "if a:\\n    b()\\nc()"}', '{"source": "if a:\\n    b()\\n    c()"}'),
]
# The three pairs that are JSON, when the server sends them as structured content with the text as its copy.
STRUCTURED = {1: ["not_assessed: changed prose"], 6: ["not_assessed: changed prose"], 12: ["broken: value-changed /source x1"]}

CASES = [Case(f"pair {number}, in a text: {old!r}", said(text(old)), (said(text(new)), ["not_assessed: changed text"])) for number, (old, new) in enumerate(PAIRS, 1)]
CASES += [Case(f"pair {at + 1}, in the structure: {PAIRS[at][0]!r}", answer(json.loads(PAIRS[at][0]), text(PAIRS[at][0])),
               (answer(json.loads(PAIRS[at][1]), text(PAIRS[at][1])), expected)) for at, expected in STRUCTURED.items()]


class Issue1720(unittest.TestCase):
    def test_issue_1720_pairs_are_never_silent(self):
        self.assertEqual(13, len(PAIRS))
        run(self, CASES)


if __name__ == "__main__":
    unittest.main()
