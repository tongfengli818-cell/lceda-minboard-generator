"""用 CLI 的内外返回结构测试失败分支；真正的 CLI 由 --eda 单独调用。"""

import json
from subprocess import CompletedProcess
import unittest

from minboard.chips import Conflict
from minboard.eda_cli import checked_result


class EdaResultTests(unittest.TestCase):
    def test_false_success_rejected(self):
        for status, outer, inner, count in [
            (1, True, True, 0), (0, False, True, 0), (0, True, False, 1),
            (0, True, False, 0), (0, True, True, 1), (0, True, True, False)
        ]:
            result = {"ok": outer, "value": {"ok": inner, "problems": [],
                      "summary": {"error": count, "warning": 0, "info": 0}}}
            proc = CompletedProcess([], status, stdout=json.dumps(result).encode())
            with self.subTest(result=result), self.assertRaises(Conflict):
                checked_result(proc, "Layout.epcb2")

    def test_malformed_or_partial_reply(self):
        for bad in [b"", b"{}", b'{"ok":true}', b'{"ok":true,"value":null}']:
            with self.assertRaises(Conflict):
                checked_result(CompletedProcess([], 0, stdout=bad), "MCU.esch2")

    def test_warnings_retained(self):
        data = {"ok": True, "value": {"ok": True,
                "summary": {"error": 0, "warning": 1, "info": 0},
                "problems": [{"message": "check", "severity": "warning", "code": "WARNING"}]}}
        report = checked_result(CompletedProcess([], 0, stdout=json.dumps(data)), "MCU.esch2")
        self.assertEqual(report["counts"]["warning"], 1)
        self.assertEqual(report["problems"][0]["code"], "WARNING")
