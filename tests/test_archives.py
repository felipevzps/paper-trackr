import unittest
from tools.check_archives import DATA, check


class ArchiveTests(unittest.TestCase):
    def test_reject_unexpected_files_and_private_content(self):
        for entry in [("paper_trackr/database/articles.db", b""),
                      ("paper_trackr/database/history.csv", b""),
                      ("paper_trackr/accounts.yml", b""),
                      ("TODO.md", b""),
                      ("PKG-INFO", b"Author-" + b"email: test@example.invalid"),
                      ("paper_trackr/app.py", b"private-" + b"fixture-canary")]:
            with self.subTest(path=entry[0]), self.assertRaises(ValueError):
                check([(name, b"") for name in DATA] + [entry])
