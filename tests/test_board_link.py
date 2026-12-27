"""覆盖原生工程归属、单页通道及未连接标识，不以同名图页代替编辑器关联。"""

import json
import tempfile
import unittest
from pathlib import Path

from minboard.__main__ import parser, run
from minboard.audit import attrs, audit, stream
from minboard.chips import C8, R8, Conflict
from minboard.importer import reference
from minboard.pill.design import MINI, PROFILE, build
from minboard.pill.native import export
from minboard.pill.template import verified_copper

from .test_audit import mutate


class BoardLinkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def generate(self, name, model=C8.name, profile="core"):
        folder = self.root / name
        args = ["--chip", model, "--size", "30x40" if profile == "core" else "52.81x20.78",
                "--profile", profile, "-o", str(folder)]
        result = run(parser().parse_args(args))
        return folder, folder / result["project"]

    def test_core_owners_and_missing_config(self):
        folder, index = self.generate("参考图", R8.name)
        config = index.parent / "sch/Main/Main.ecfg"
        key = next(iter(json.loads(index.read_bytes())["profile"]["boards"]))
        config.write_bytes(config.read_bytes().replace(key.encode(), b"1234567890abcdef"))
        for operation in (lambda: audit(folder), lambda: reference(index, C8)):
            with self.assertRaisesRegex(Conflict, "归属不同"):
                operation()
        config.unlink()
        with self.assertRaisesRegex(Conflict, "Main.ecfg"):
            audit(folder)

    def test_channel_creation_order(self):
        folder, index = self.generate("通道")
        pcb = index.parent / "pcb/Layout.epcb2"
        mutate(pcb, "COMPONENT", lambda p: p["attrs"]["Channel ID"] == "$1I12",
               lambda p: p["attrs"].update({"Channel ID": "$1I2"}))
        with self.assertRaisesRegex(Conflict, "器件通道"):
            audit(folder)

    def test_mark_belongs_to_a_real_nc_pin(self):
        folder, index = self.generate("未接脚")
        page = index.parent / "sch/Main/MCU.esch2"
        mutate(page, "ATTR", lambda p: p["key"] == "NO_CONNECT", lambda p: p.update(parentId="unknown"))
        with self.assertRaisesRegex(Conflict, "无连接标记"):
            audit(folder)
        with self.assertRaisesRegex(Conflict, "无连接标记"):
            reference(page, R8)

    def test_both_packages_on_grid(self):
        for model, count in ((C8, 32), (R8, 46)):
            folder, index = self.generate(model.name, model.name)
            docs = stream(index.parent / "sch/Main/MCU.esch2")
            sheet, = (doc for kind, doc in docs.values() if kind == "SCH_PAGE")
            self.assertEqual(sum(a["key"] == "NO_CONNECT" for a in sheet["ATTR"].values()), count)
            self.assertEqual(audit(folder)["open"], count)
            for inst in sheet["COMPONENT"].values():
                self.assertTrue(all(inst[k] % 5 == 0 for k in ("x", "y")))
            for line in sheet["LINE"].values():
                self.assertTrue(all(line[k] % 5 == 0 for k in ("startX", "startY", "endX", "endY")))

    def test_unfitted_display_and_bom(self):
        folder, index = self.generate("Plus", profile=PROFILE)
        pcb = index.parent / "pcb/Layout.epcb2"
        doc, = (d for kind, d in stream(pcb).values() if kind == "PCB")
        names = {v["Designator"]: v for v in attrs(doc).values() if "Designator" in v}
        self.assertEqual({r for r, v in names.items() if v.get("Add into BOM") == "no"},
                         {"R2", "R10", "U3", "C13", "P4", "SB1"})
        page = index.parent / "sch/Main/MCU.esch2"
        sheet, = (d for kind, d in stream(page).values() if kind == "SCH_PAGE")
        self.assertTrue(any("R2 默认不装" in t["value"] for t in sheet["TEXT"].values()))
        mutate(page, "ATTR", lambda p: p["key"] == "Name" and p["value"] == "W25Q32JVSSIQ",
               lambda p: p.update(value="W25Q32JVSSIQ DNP"))
        with self.assertRaisesRegex(Conflict, "跨图示值"):
            audit(folder)

    def test_old_mini_and_plus_still_reproducible(self):
        for profile in (MINI, PROFILE):
            legacy = build(profile, schema=2)
            newer = build(profile)
            self.assertEqual(legacy["board"], newer["board"])
            self.assertEqual(verified_copper(legacy), verified_copper(newer))
            base = self.root / profile
            old = export(base, legacy, verified_copper(legacy))
            (base / "plan.json").write_text(json.dumps(legacy), encoding="utf-8")
            self.assertFalse((old.parent / "sch/Main/Main.ecfg").exists())
            self.assertTrue(audit(base)["ok"])
            _, index = self.generate(profile + "-new", profile=profile)
            self.assertTrue((index.parent / "sch/Main/Main.ecfg").exists())
