"""环境自检不得启动工程或把工具缺失解释成 DRC 结论。"""

import unittest
from unittest.mock import patch

from minboard.chips import Conflict
from minboard.doctor import probe


class DoctorTests(unittest.TestCase):
    def test_missing_cli_and_shell(self):
        with patch("minboard.doctor.shutil.which",return_value=None), \
                patch("minboard.doctor.cli_version",side_effect=Conflict("EDA_VERSION","unknown")):
            report = probe("unused")
        self.assertFalse(report["ok"])
        self.assertEqual(report["stage"],"environment")
        self.assertNotIn("drc",report)
        failed = {r["name"] for r in report["checks"] if not r["ok"]}
        self.assertTrue({"lceda-pro","PowerShell"} <= failed)

    def test_reports_real_package_resources(self):
        with patch("minboard.doctor.shutil.which",return_value=None), \
                patch("minboard.doctor.cli_version",return_value="test-only"):
            report = probe("unused")
        rows = {r["name"]:r for r in report["checks"]}
        self.assertTrue(rows["MinBoard"]["ok"])
        self.assertEqual(rows["lceda-pro"]["version"],"test-only")
