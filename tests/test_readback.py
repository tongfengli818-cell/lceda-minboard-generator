"""独立测试离线回读的判定和会话保护。这里构造 API 边界，原生数据另用真实客户端验收。"""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from minboard.__main__ import parser, run
from minboard.chips import Conflict
from minboard.readback import compare, inspect_copy, prepare


class NativeCheckTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"board": {
            "nets": {"P": ["C1.1", "C2.1"], "G": ["C1.2", "C2.2"]},
            "parts": [
                {"ref": ref, "value": "100n", "layer": layer, "pads": [
                    {"pad": 1, "net": "P", "x": 2.54, "y": 2.54 * layer},
                    {"pad": 2, "net": "G", "x": 5.08, "y": 2.54 * layer},
                ]} for ref, layer in (("C1", 1), ("C2", 2))
            ]
        }}
        self.ids = dict(board="b", sch="s", sheet="p", pcb="d", routed=True)
        entries = [
            dict(ref=f"C{i}", channel=f"$1I{i}", name="100n", value="100n", fit="yes",
                 unique=f"u{i}", device="D", footprint="F", pins=[["1", "P"], ["2", "G"]])
            for i in (1, 2)
        ]
        stage = dict(state="passed", count=0, rats=0, violations=[])
        self.data = dict(
            fromSheet="b", fromPcb="b", boards=[["b", "s", "d", ["p"]]],
            checked=2, overlaps=0, skipped=0, schIssues=[],
            sch=entries, pcb=copy.deepcopy(entries),
            refs=[dict(id=str(i) * 16, ref=f"C{i}") for i in (1, 2)],
            pads=[dict(id=str(i) * 16 + str(n) * 16, number=str(n), net=net,
                       layer=i, x=100 * n, y=100 * i)
                  for i in (1, 2) for n, net in ((1, "P"), (2, "G"))],
            before=stage, after=stage.copy(),
        )

    def check(self):
        return compare(self.plan, self.ids, self.data)

    def test_pre_layout_never_claims_routed(self):
        self.ids["routed"] = False
        self.data.update(before=dict(state="failed", count=4, rats=2, violations=["No Connection"] * 4),
                         after=None)
        result = self.check()
        self.assertEqual(result["stage"], "placement")
        self.assertEqual(result["pcb"]["drc"], "failed")
        self.data["before"]["violations"][0] = "Clearance"
        with self.assertRaises(Conflict):
            self.check()

    def test_both_layers_and_repour_required(self):
        self.assertEqual(self.check()["pins"], 4)
        base = self.data
        for path, value in [
            (["fromSheet"], "another"), (["pcb", 1, "channel"], "$1I1"), (["sch", 0, "unique"], "other"),
            (["pcb", 0, "pins", 1, 1], "P"), (["pads", 2, "layer"], 1), (["pads", 3, "x"], 209),
            (["pads", 0, "net"], "G"), (["after", "rats"], 1), (["before", "count"], 1),
            (["after"], None), (["overlaps"], 1), (["schIssues"], ["CHECKFLOATPIN"]),
            (["pcb", 1, "name"], "100n DNP"), (["pcb", 1, "fit"], "no"),
        ]:
            self.data = copy.deepcopy(base)
            item = self.data
            for key in path[:-1]:
                item = item[key]
            item[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(Conflict):
                self.check()

    def test_prepare_only_copies_known_inputs(self):
        with tempfile.TemporaryDirectory() as root:
            parent = Path(root)
            folder = parent / "样例"
            result = run(parser().parse_args(["--chip", "STM32F103C8T6", "--size", "25x40", "-o", str(folder)]))
            index = folder / result["project"]
            (index.parent / "extra.txt").write_text("ignore me", encoding="utf-8")
            source = {f: f.read_bytes() for f in folder.rglob("*") if f.is_file()}
            copy_index, _, _ = prepare(folder, parent / "work")
            self.assertFalse((copy_index.parent / "extra.txt").exists())
            self.assertEqual({f: f.read_bytes() for f in folder.rglob("*") if f.is_file()}, source)

    @patch("minboard.readback.call")
    def test_do_not_close_foreign_session(self, call):
        with tempfile.TemporaryDirectory() as root:
            index = Path(root) / "copy/test/test.eprj3"
            call.side_effect = [{"sessionId": "abc"}, [
                dict(sessionId="abc", origin="cli", status="alive", mode="OFFLINE",
                     headless=True, path=str(index.parent / "other.eprj3"))
            ]]
            with self.assertRaises(Conflict):
                inspect_copy("eda", index, self.ids)
            self.assertEqual(call.call_count, 2)

    @patch("minboard.readback.call")
    def test_close_own_copy_on_invoke_failure(self, call):
        with tempfile.TemporaryDirectory() as root:
            index = Path(root) / "copy/test/test.eprj3"
            session = dict(sessionId="abc", origin="cli", status="alive", mode="OFFLINE",
                           headless=True, path=str(index))
            call.side_effect = [{"sessionId": "abc"}, [session], Conflict("TEST", "失败"),
                                {"sessionId": "abc", "status": "closed"}]
            with self.assertRaisesRegex(Conflict, "失败"):
                inspect_copy("eda", index, self.ids)
            self.assertEqual(call.call_args.args, ("eda", "session", "close", "--session", "abc"))
            script = (Path(root) / "inspect.js").read_text(encoding="utf-8")
            self.assertEqual(json.loads(script.split("const expected = ")[1].split(";")[0]), self.ids)
