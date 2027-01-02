"""生产层反例。所有输入都是测试内构造的小图，不需要客户工程和专业版。"""

from io import BytesIO
import unittest
import zipfile

from minboard.chips import Conflict

try:
    import shapely

    GEOMETRY = int(shapely.__version__.split(".")[0]) >= 2
except ImportError:
    GEOMETRY = False


def gerber(data):
    return "%FSLAX45Y45*%\n%MOMM*%\n%ADD10C,0.4*%\nG75*\nG54D10*\n"+data+"\nM02*\n"


@unittest.skipUnless(GEOMETRY, "需要 Shapely 2")
class Layers(unittest.TestCase):
    def test_review_links_follow_profile(self):
        from minboard.pill.inspection import review_template
        from .test_report import ReviewHTML

        for core in (True, False):
            with self.subTest(core=core):
                doc = ReviewHTML()
                doc.feed(review_template(core))
                common = {"parts.csv", "verification.json", "routing-review.json", "manufacturing-check.json"}
                expected = {"report.html", "peripheral-review.csv"} if core else {"index.html", "design-check.json"}
                self.assertEqual(set(doc.links), common | expected)

    def test_gerber_polarities_and_curves(self):
        from shapely.geometry import Point
        from minboard.pill.artwork import image, primitives

        copper = gerber("G36*\nG01X0Y0D02*\nG01X400000Y0D01*\nG01X400000Y200000D01*\n"
                        "G01X0Y200000D01*\nG01X0Y0D01*\nG37*\n%LPC*%\nG01X50000Y50000D03*\n"
                        "G01X200000Y100000D03*\n%LPD*%\nG01X200000Y100000D03*")
        region = image(primitives(copper))
        self.assertFalse(region.covers(Point(.5, .5)))
        self.assertTrue(region.covers(Point(2, 1)))
        arc = image(primitives(gerber("G01X100000Y0D02*\nG03X0Y100000I-100000J0D01*")))
        self.assertTrue(arc.covers(Point(.707, .707)))
        self.assertFalse(arc.covers(Point(.5, .5)))

    def test_fail_closed_for_unknown_command_or_unit(self):
        from minboard.pill.artwork import primitives, read_layers

        source = gerber("G01X0Y0D02*\nG01X50000Y50000D01*")
        for damaged in (source.replace("MM", "IN"), source.replace("G01", "G02"),
                        source.replace("M02*", ""), source.replace("D01*", "D01*\nG36*")):
            with self.assertRaises(Conflict):
                list(primitives(damaged))
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr("Gerber_TopLayer.GTL", source)
        with self.assertRaises(Conflict):
            read_layers(buf.getvalue())

    def test_drill_slots_and_missing_bore(self):
        from minboard.pill.artwork import drills
        from minboard.pill.fabrication import holes_match

        src = "M48\nMETRIC,LZ,0000.00000\nT01C0.60000\n%\nG05\nG90\nT01\nX1Y1G85X2Y1\nX4Y1\nM30"
        slot, hole = drills(src)
        self.assertEqual(slot.bounds, (.7, .7, 2.3, 1.3))
        holes_match([slot, hole], [hole, slot], "槽")
        with self.assertRaises(Conflict):
            holes_match([hole, hole], [slot, hole], "错槽")
        with self.assertRaises(Conflict):
            holes_match([slot], [slot, hole], "缺孔")

    def test_copper_graph_needs_a_plated_wall(self):
        from shapely.geometry import Point, box
        from minboard.pill.fabrication import connectivity

        pad = box(0, 0, 2, 2)
        views = {1: dict(records=[("Pad", "S", "U1.1", pad), ("Pad", "", "J.1", box(3, 0, 4, 1))]),
                 2: dict(records=[("Pad", "S", "D.1", pad)])}
        pads = {name: dict(npth=False, net=net) for name, net in [("U1.1", "S"), ("D.1", "S"), ("J.1", "")]}
        bare = [Point(8, 8).buffer(.2)]
        # 这个附加网络用于实测间距，两个 NC 在钻后仍应相互绝缘。
        views[1]["records"].append(("Pad", "", "J.2", box(4.3, 0, 5, 1)))
        pads["J.2"] = dict(npth=False, net="")
        bore = [Point(1, 1).buffer(.3)]
        self.assertEqual(connectivity(views, pads, bore, bare)["nets"], 1)
        with self.assertRaisesRegex(Conflict, "不连通"):
            connectivity(views, pads, [], bare)
        views[1]["records"].append(("Track", "", "", box(3.9, .4, 4.4, .6)))
        with self.assertRaisesRegex(Conflict, "短接"):
            connectivity(views, pads, bore, bare)
        views[1]["records"][-1] = ("Copper", "GND", "", box(6, .4, 7, .6))
        with self.assertRaisesRegex(Conflict, "孤立"):
            connectivity(views, pads, bore, bare)
