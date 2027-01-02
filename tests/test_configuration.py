"""核心板可配置接口与换封装回归。覆盖 CLI 真实文件、逐脚差异与拒绝路径，不启动外部 EDA。"""

from copy import deepcopy
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from minboard.__main__ import parser, run
from minboard.audit import audit
from minboard.chips import C8, R8, Conflict
from minboard.configuration import checked_chip, changes, interfaces, json_input, prepare, read_pins
from minboard.migrate import example
from minboard.silk import silk
from minboard.studio import options, project_zip

EX = Path(__file__).resolve().parents[1]/"examples"


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.config = json_input(EX/"c8-interfaces.json")
        self.rules = json_input(EX/"c8-peripheral-rules.json")
        self.table = read_pins(EX/"pins-c8.csv")

    def generate(self, *args, size="32.75x42.22"):
        folder = self.dir/"plan"
        result = run(parser().parse_args(["--chip", C8.name, "--size", size, "-o", str(folder), *map(str,args)]))
        return result, folder, json.loads((folder/"plan.json").read_bytes())

    def test_custom_interfaces_use_board_edges(self):
        r, out, p = self.generate("--config", EX/"c8-interfaces.json")
        self.assertEqual((r["parts"], r["nets"], r["connected_pins"]), (14, 11, 49))
        self.assertEqual(audit(out)["nets"], 11)
        parts = {obj["ref"]: obj for obj in p["board"]["parts"]}
        self.assertEqual([pad["net"] for pad in parts["J1"]["pads"]], ["GND","VCC3V3"])
        self.assertEqual([pad["net"] for pad in parts["J2"]["pads"]], ["VCC3V3","SWDIO","GND","SWCLK"])
        self.assertEqual([pad["net"] for pad in parts["J3"]["pads"]], ["TX","RX","SCL","SDA","GND"])
        self.assertEqual(p["board"]["nets"]["NRST"], ["U1.7","C9.1"])
        self.assertEqual(p["board"]["nets"]["SDA"], ["U1.43","J3.4"])
        labels = silk(p["board"])[1]
        self.assertGreater(labels[0].x, parts["J1"]["x"])
        self.assertGreater(labels[2].y, parts["J2"]["y"])
        self.assertLess(labels[6].x, parts["J3"]["x"])
        _, larger = prepare(example(C8), C8, (40.75,50.22), {"config":self.config}, generated=True)
        alt = {part["ref"]:part for part in larger["board"]["parts"]}
        for ref, dx, dy in [("J1",0,4), ("J2",4,0), ("J3",8,4)]:
            self.assertAlmostEqual(alt[ref]["x"]-parts[ref]["x"], dx)
            self.assertAlmostEqual(alt[ref]["y"]-parts[ref]["y"], dy)

    def test_no_gpio_keeps_required_debug_and_reset(self):
        cfg = {"schema":1, "target":C8.name, "gpio":{"signals":[]}}
        _, p = prepare(example(C8), C8, (25,40), {"config":cfg}, generated=True)
        self.assertNotIn("J3", [a["ref"] for a in p["board"]["parts"]])
        self.assertEqual(p["board"]["nets"]["SWCLK"], ["U1.37","J2.4"])

    def test_reject_bad_interface_fields(self):
        for entry in [dict(power={"edge":"under"}), dict(power={"order":"5v-gnd"}), dict(swd={"mode":"jtag"}),
                      dict(gpio={"signals":[["PA13","IO"]]}),dict(gpio={"signals":[["PA2","TX"],["PA2","RX"]]}),
                      dict(swd={"offset_mm":True}),dict(swd={"offset_mm":float("nan")}),
                      dict(power={"offset_mm":.0001}),dict(unknown={}),dict(schema=True)]:
            with self.subTest(entry=entry), self.assertRaises(Conflict):
                interfaces({**self.config,**entry}, C8)

    def test_gpio_must_not_short_or_discard(self):
        with self.assertRaisesRegex(Conflict,"原图"):
            prepare(example(R8), C8, (35,40), {"config":self.config})
        for pin, net in (("PA2","GND"), ("PA3","TX"), ("OSC_IN","INPUT"), ("PB5","bad name")):
            cfg = deepcopy(self.config)
            cfg["gpio"]["signals"] = [["PA0","TX"], [pin,net]]
            with self.subTest(pin=pin), self.assertRaises(Conflict):
                prepare(example(C8), C8, (35,40), {"config":cfg}, generated=True)

    def test_ordered_and_disordered_target_pin_tables(self):
        for t, rows in [(C8,self.table),(R8,read_pins(EX/"pins-r8.csv"))]:
            self.assertEqual(checked_chip(t,rows[::-1]),t)
            for bad in (rows[1:], rows[1:]+rows[-1:], [[t.name,1,"PC0"],*rows[1:]], [[t.name,True,"VBAT"],*rows[1:]]):
                with self.assertRaises(Conflict):
                    checked_chip(t,bad)
        with self.assertRaises(Conflict):
            checked_chip(C8,read_pins(EX/"pins-r8.csv"))

    def test_invalid_csv_json(self):
        f = self.dir/"input"
        for raw in ('ref,pad,signal\n','chip,pad,signal\nA,+2,B\n','chip,pad,signal\n"a,1,B\n'):
            f.write_text(raw,encoding="utf8")
            with self.assertRaises(Conflict):
                read_pins(f)
        for raw in ('{"x":1,"x":2}', "[]" ,"{", " "*65537):
            f.write_text(raw,encoding="utf8")
            with self.assertRaises(Conflict):
                json_input(f)

    def test_rule_edits_change_bom_and_native_value(self):
        r, out, p = self.generate("--reference", EX/"r8-uart.json", "--target-pins", EX/"pins-c8.csv",
                                  "--peripheral-rules", EX/"c8-peripheral-rules.json",size="25x40")
        self.assertEqual(audit(out)["parts"],14)
        with (out/"peripheral-review.csv").open(encoding="utf-8-sig") as src:
            rows = {row[0]:row[1:] for row in csv.reader(src)}
        self.assertEqual(rows["C5"][:4],["4.7uF","4.7uF","10uF","改值"])
        self.assertEqual(rows["C4"][3],"移除")
        self.assertEqual(rows["C5"][-1],"请人工复核")
        self.assertIn("10uF",(out/"parts.csv").read_text("utf-8-sig"))
        self.assertIn("10uF",(out/r["project"]).parent.joinpath("sch/Main/MCU.esch2").read_text("utf8"))
        self.assertIn("10 µF",(out/"report.html").read_text("utf8"))
        self.assertIn(b"report.html",project_zip(out,r["project"]))
        p["inputs"]["peripheral_rules"]["changes"][0]["value"] = "22uF"
        (out/"plan.json").write_text(json.dumps(p),encoding="utf8")
        with self.assertRaises(Conflict):
            audit(out)

    def test_conflicting_peripheral_rules(self):
        for delta in (dict(ref="C4"),dict(value="10k"),dict(expected="3uF"),dict(value="0uF"),
                      dict(value="4.7uF"),dict(value="=42"),dict(reason="=A1"),dict(reason="")):
            rules = deepcopy(self.rules)
            rules["changes"][0].update(delta)
            with self.assertRaises(Conflict):
                changes(C8,rules)
        self.rules["changes"] *= 2
        with self.assertRaises(Conflict):
            changes(C8,self.rules)

    def test_conflict_reports_real_objects_and_no_folder(self):
        with self.assertRaises(Conflict) as caught:
            self.generate(size="12x12")
        error = caught.exception.issue
        self.assertEqual((error["ref"],error["other"]),("J1","U1"))
        self.assertEqual(error["center_mm"],[6,2.27])
        self.assertFalse((self.dir/"plan").exists())

    def test_non_core_profiles_never_ignore_input(self):
        for args in (["--profile","classic-auto","--config",EX/"c8-interfaces.json"],["--inspect"],["--adaptive"]):
            with self.assertRaises(Conflict):
                self.generate(*args)

    def test_interface_data_never_becomes_a_command_line(self):
        form = dict(mode="core",size="32.75x42.22",chip="C8",search="first")
        fields = {k:self.config[k] for k in ("power","swd","gpio")}
        self.assertEqual(options(form),options(dict(form,interfaces=fields)))
        for invalid in ({"out":"remote"}, {"power":{"edge":"--out"}}, {"gpio":{"signals":[["PC0","TX"]]}}):
            with self.assertRaises(Conflict):
                options(dict(form,interfaces=invalid))
