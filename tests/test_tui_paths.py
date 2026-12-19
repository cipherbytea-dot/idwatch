"""Regression tests for TUI path resolution and project root lookup."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from idwatch_core.grouping import GroupingState
from idwatch_core.tui.app import _project_root
from idwatch_core.tui.data import TUIDataSource


class TestTuiPaths(unittest.TestCase):
    def test_relative_worklist_path_is_absolute(self):
        source = TUIDataSource("live", GroupingState(), worklist_path="report.csv")
        self.assertTrue(os.path.isabs(source.get_worklist_path()))
        self.assertEqual(
            source.get_findings_path(),
            os.path.join(os.path.dirname(os.path.abspath("report.csv")),
                         "findings.html"),
        )

    def test_project_root_contains_autorize_package(self):
        root = _project_root()
        self.assertTrue(
            os.path.exists(os.path.join(root, "autorize", "autorize.py")),
            root,
        )
        self.assertTrue(
            os.path.exists(os.path.join(root, "idwatch.py")),
            root,
        )


if __name__ == "__main__":
    unittest.main()
