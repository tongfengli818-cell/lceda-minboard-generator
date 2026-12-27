"""从全新临时目录执行公开命令，检查机器输出、失败语义与原文件保护。"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CommandTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.work = Path(td.name)

    def command(self, *extra, folder="结果", size="25x40", expected=0):
        run = subprocess.run(
            [sys.executable, "-m", "minboard", "--chip", "STM32F103C8T6", "--size", size,
             "-o", str(self.work / folder), *extra],
            cwd=ROOT, encoding="utf-8", capture_output=True, timeout=20, check=False)
        self.assertEqual(run.returncode, expected, run.stderr + run.stdout)
        return json.loads(run.stdout)

    def test_same_inputs_reproduce_same_bytes(self):
        ref = self.work / "源 文件.json"
        ref.write_bytes((ROOT / "examples/r8-uart.json").read_bytes())
        before = ref.read_bytes()
        args = ("--reference", str(ref))
        result = self.command(*args)
        self.assertEqual(result["parts"], 14)
        self.assertEqual(result["connected_pins"], 46)
        self.assertEqual(ref.read_bytes(), before)
        self.command(*args, folder="复测")
        base = self.work / "结果"
        files = [p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()]
        for name in ("reference.json", "plan.json", "parts.csv", "pin-map.csv", "nets.csv",
                     "verification.json", result["project"],
                     "MinBoard-STM32F103C8T6/sch/Main/MCU.esch2", "MinBoard-STM32F103C8T6/pcb/Layout.epcb2"):
            self.assertIn(name, files)
        self.assertFalse(result["format_checked"])
        for name in files:
            self.assertEqual((self.work / "结果" / name).read_bytes(),
                             (self.work / "复测" / name).read_bytes(), name)

    def test_simple_path_and_preexisting_output(self):
        self.assertTrue(self.command()["ok"])
        before = (self.work / "结果" / "plan.json").read_bytes()
        result = self.command(size="25x35", expected=2)
        self.assertEqual(result["error"]["code"], "OUTPUT_EXISTS")
        self.assertEqual((self.work / "结果" / "plan.json").read_bytes(), before)

    def test_conflict_does_not_publish_or_modify(self):
        for args, code in [
            (["--reference", "examples/r8-require-pc0.json"], "SIGNAL_UNAVAILABLE"),
            (["--reference", "missing.json"], "REFERENCE_READ"),
            (["--chip", "STM32F103"], "UNSUPPORTED_PART"),
        ]:
            self.assertEqual(self.command(*args, expected=2)["error"]["code"], code)
        self.assertEqual(self.command(size="12x12", expected=2)["error"]["code"], "FIXED_OVERLAP")
        self.assertFalse(any(self.work.iterdir()))

    def test_failed_native_check_leaves_no_artifact(self):
        result = self.command("--eda", str(self.work / "缺少客户端.exe"), expected=2)
        self.assertEqual(result["error"]["code"], "EDA_UNAVAILABLE")
        self.assertFalse(any(self.work.iterdir()))
