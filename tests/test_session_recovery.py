from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from cognate_stage1 import session_recovery as recovery


class SessionRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "opencode.db"
        self.repo = self.root / "repo"
        self.repo.mkdir()
        with sqlite3.connect(self.db) as conn:
            conn.execute("CREATE TABLE session (id TEXT PRIMARY KEY, parent_id TEXT, project_id TEXT, "
                         "directory TEXT, title TEXT, time_created INTEGER, time_updated INTEGER, agent TEXT)")
            rows = [
                ("ses_parent", None, "p", str(self.repo), "Parent", 1, 3, "vibe-coder"),
                ("ses_child", "ses_parent", "p", str(self.repo), "Implement UI", 2, 3, "implementer-worker"),
                ("ses_other", None, "p", str(self.repo), "Other", 2, 3, "vibe-coder"),
                ("ses_wrong", "ses_other", "p", str(self.repo), "Other child", 2, 3, "implementer-worker"),
                ("ses_cross", "ses_parent", "q", str(self.repo), "Wrong project", 2, 3, "implementer-worker"),
                ("ses_dir", "ses_parent", "p", str(self.root), "Wrong directory", 2, 3, "implementer-worker"),
                ("ses_grand", "ses_child", "p", str(self.repo), "Grandchild", 2, 3, "implementer-worker"),
            ]
            conn.executemany("INSERT INTO session VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)

    def test_read_only_direct_children(self):
        before = self.db.read_bytes()
        result = recovery.discover_db("ses_parent", self.repo, self.db)
        self.assertEqual([c["id"] for c in result["children"]], ["ses_child"])
        self.assertEqual(result["children"][0]["live_status"], "unknown")
        self.assertFalse(result["live_status_verified"])
        self.assertEqual(self.db.read_bytes(), before)

    def test_missing_db_does_not_create_it(self):
        missing = self.root / "missing.db"
        with self.assertRaises(ValueError):
            recovery.discover_db("ses_parent", self.repo, missing)
        self.assertFalse(missing.exists())

    def test_wrong_parent_directory_and_invalid_id(self):
        for parent, directory in (("ses_missing", self.repo), ("ses_parent", self.root),
                                  ("ses_parent' OR 1=1", self.repo)):
            with self.assertRaises(ValueError):
                recovery.discover_db(parent, directory, self.db)

    def test_schema_failure(self):
        empty = self.root / "empty.db"
        with sqlite3.connect(empty):
            pass
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            recovery.discover_db("ses_parent", self.repo, empty)

    def test_server_filters_children_and_preserves_uncertainty(self):
        parent = {"id": "ses_parent", "directory": str(self.repo), "projectID": "p"}
        child = {**parent, "id": "ses_child", "parentID": "ses_parent"}
        other = {**child, "id": "ses_wrong", "parentID": "ses_other"}
        for statuses, expected in (({"ses_child": {"type": "busy"}}, "busy"),
                                   ({"ses_child": {"type": "retry"}}, "retry"),
                                   ({}, "not-listed")):
            with patch.object(recovery, "get_json", side_effect=[parent, [child, other], statuses]):
                result = recovery.discover_server("ses_parent", self.repo, "http://127.0.0.1:1234")
            self.assertEqual([c["id"] for c in result["children"]], ["ses_child"])
            self.assertEqual(result["children"][0]["live_status"], expected)
            self.assertFalse(result["live_status_verified"])

    def test_rejects_unverified_remote_or_redirectable_urls(self):
        for url in ("https://example.com:123", "http://127.0.0.1:123/path",
                    "http://user:pass@localhost:123", "http://localhost"):
            with self.assertRaises(ValueError):
                recovery.get_json(url, "/session/status", self.repo)


if __name__ == "__main__":
    unittest.main()
