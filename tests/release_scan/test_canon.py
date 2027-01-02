"""The canonical form: which values are the same, and how a place in a value is written."""

import unittest

from scanner.canon import EACH, canon, digest, path, pointer


class Canon(unittest.TestCase):
    def test_canonical_form(self):
        different = [
            ("true and one", True, 1),
            ("an integer and a fraction", 1, 1.0),
            ("an object and a list", {}, []),
            ("a text of braces and an object", "{}", {}),
            ("a dotted key and a nested one", {"a.b": 1}, {"a": {"b": 1}}),
            ("two lone surrogates", "\ud800", "\ud801"),
            ("a lone surrogate and a question mark", "\ud800", "?"),
            ("the other surrogate and a question mark", "\ud801", "?"),
            ("null and nothing said", None, ""),
            ("a letter and its capital", "a", "A"),
            ("two spellings of one letter", "\u00e9", "e\u0301"),
            ("a line end and another", "a\n", "a\r\n"),
            ("a space more", "a b", "a  b"),
            ("a list and its reverse", [1, 2], [2, 1]),
        ]
        for name, one, other in different:
            with self.subTest(name):
                self.assertNotEqual(canon(one), canon(other))
                self.assertNotEqual(digest(one), digest(other))
        same = [
            ("keys in another order", {"a": 1, "b": [2]}, {"b": [2], "a": 1}),
            ("one fraction written twice", 1.0, 1.00),
            ("an exponent", 100.0, 1e2),
        ]
        for name, one, other in same:
            with self.subTest(name):
                self.assertEqual(canon(one), canon(other))
                self.assertEqual(digest(one), digest(other))
        self.assertEqual('{"a":[1,"\\u044f"],"b":null}', canon({"b": None, "a": [1, "\u044f"]}))
        self.assertTrue(canon("\ud800").isascii())
        self.assertRegex(digest({"a": 1}), r"\A[0-9a-f]{16}\Z")
        for name, value in (("NaN", float("nan")), ("Infinity", float("inf")), ("NaN inside", {"a": [float("nan")]})):
            with self.subTest(name), self.assertRaises(ValueError):
                canon(value)
        written = [
            ((), ""),
            (("a", "b"), "/a/b"),
            (("a/b",), "/a~1b"),
            (("a~b",), "/a~0b"),
            (("~1",), "/~01"),
            (("",), "/"),
            (("a", ""), "/a/"),
            (("rows", EACH, "name"), "/rows/*/name"),
            (("rows", 0), "/rows/0"),
            (("a.b", "c d", "\u044f"), "/a.b/c d/\u044f"),
        ]
        for segments, text in written:
            with self.subTest(text):
                self.assertEqual(text, pointer(segments))
                if 0 not in segments:
                    self.assertEqual(segments, path(text))
        self.assertEqual(("rows", "0"), path("/rows/0"))  # digits name a key: an item of an array is reached by *
        self.assertEqual("/*", pointer(("*",)))  # a key named * is written as every item is,
        self.assertEqual((EACH,), path("/*"))  # so a pointer cannot name it
        for name, text in (("no leading slash", "a/b"), ("a lone tilde", "/a~"), ("an unknown escape", "/a~2b"), ("not a text", ["a"]), ("a star alone", "*")):
            with self.subTest(name), self.assertRaises(ValueError):
                path(text)


if __name__ == "__main__":
    unittest.main()
