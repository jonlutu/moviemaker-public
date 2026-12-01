"""ids, safe paths and the adults-only text check."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import os
import unittest

import config
from lib import safety, store


class Ids(unittest.TestCase):
    def test_good_ids(self):
        for s in ("abc123", "a1b2c3d4e5", "0123456789abcdef", store.new_id(), store.new_id(8), store.new_id(16)):
            self.assertTrue(store.valid_id(s), s)

    def test_bad_ids(self):
        for s in ("", "abc", "ABCDEF", "abc-123", "abc_123", "../etc", "a" * 17, "abc123\n", "abc 123", None, 123456,
                  "abc123/..", "%2e%2e%2fabc"):
            self.assertFalse(store.valid_id(s), repr(s))


class Paths(unittest.TestCase):
    def test_data_path_stays_inside(self):
        base = os.path.realpath(config.DATA)
        self.assertTrue(store.data_path("cast", "abc123.png").startswith(base + os.sep))
        for bad in (("..",), ("..", "x"), ("cast", "..", "..", "x"), ("/etc/passwd",), ("projects", "../../x")):
            with self.assertRaises(ValueError, msg=bad):
                store.data_path(*bad)

    def test_symlink_cannot_escape(self):
        link = os.path.join(os.path.realpath(config.DATA), "sneaky")
        if not os.path.lexists(link):
            os.symlink("/etc", link)
        with self.assertRaises(ValueError):
            store.data_path("sneaky", "passwd")

    def test_file_whitelist(self):
        self.assertIsNotNone(store.file_path("cast", "abc123.png"))
        self.assertIsNotNone(store.file_path("candidates", "0123456789ab.png"))
        self.assertIsNotNone(store.file_path("previews", "0123456789abcdef0123.wav"))
        for kind, name in (("cast", "abc123.wav"), ("cast", "../cast.json"), ("projects", "abc123.png"),
                           ("cast", "abc123"), ("cast", ".png"), ("cast", "ABC123.png"), ("", "abc123.png"),
                           ("previews", "abc123.png"), ("cast", "abc123.png/../../x.png")):
            self.assertIsNone(store.file_path(kind, name), (kind, name))

    def test_still_path(self):
        self.assertTrue(store.still_path("abc123", "def456").endswith("/projects/abc123/stills/def456.png"))
        self.assertIsNone(store.still_path("..", "def456"))
        self.assertIsNone(store.still_path("abc123", "../x"))

    def test_project_dir_rejects_bad_id(self):
        for bad in ("..", "a/b", "", "ABCDEF"):
            with self.assertRaises(ValueError):
                store.project_dir(bad)

    def test_json_round_trip(self):
        p = store.data_path("t", "x.json")
        store.write_json(p, {"a": ["é", 1]})
        self.assertEqual(store.read_json(p, None), {"a": ["é", 1]})
        self.assertEqual(store.read_json(store.data_path("t", "missing.json"), 7), 7)


class Safety(unittest.TestCase):
    def test_refuses_minor_words(self):
        for t in ("a 16 year old girl", "teenage boy on a bike", "the kids play outside", "a schoolgirl uniform",
                  "she is 12 years old", "a toddler laughs", "young girl at the window", "17yo", "a child's toy"):
            self.assertIsNotNone(safety.check(t), t)

    def test_allows_adult_text(self):
        for t in ("a woman in her thirties pours coffee", "a 35 year old man", "kidding around", "an 18 year old",
                  "a minor scratch on the car", "her 40-year-old brother", ""):
            self.assertIsNone(safety.check(t), t)

    def test_checks_every_text(self):
        self.assertIsNotNone(safety.check("fine", "also fine", "a teenager"))
        self.assertEqual(safety.find_minor(*safety.walk_strings({"a": ["x", {"b": "two kids"}]})), "kids")

    def test_clean(self):
        self.assertEqual(safety.clean("  a \n b\t c  ", 5), "a b c")
        self.assertEqual(safety.clean_multiline("a  b\n\n\n\nc ", 99), "a b\n\nc")


if __name__ == "__main__":
    unittest.main()
