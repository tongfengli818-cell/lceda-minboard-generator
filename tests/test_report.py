"""核对离线报告的静态内容、表格、附件与不依赖可选工具的路径。"""

from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from minboard.__main__ import parser, run
from minboard.chips import C8, Conflict
from minboard.report import html
from .test_migrate import EXAMPLES


class ReviewHTML(HTMLParser):
    """从最终 HTML 实际标签读取可见信息，不假定模板原样正确。"""

    def __init__(self):
        super().__init__()
        self.table = ""
        self.rows, self.links, self.images, self.scripts = [], [], [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            self.links.append(a.get("href"))
        if tag == "script" and "src" in a:
            self.scripts.append(a["src"])
        if tag == "img" and "src" in a:
            self.images.append(a["src"])
        if tag == "tbody":
            self.table = a.get("id")
        if tag == "tr" and self.table == "pins":
            self.rows.append((a, []))

    def handle_endtag(self, tag):
        if tag == "tbody":
            self.table = ""

    def handle_data(self, data):
        if self.table == "pins" and data.strip():
            self.rows[-1][1].append(data.strip())


class ReportTests(unittest.TestCase):
    def test_markers_and_relative_links(self):
        with TemporaryDirectory() as temp:
            dest = Path(temp) / "核对单"
            run(parser().parse_args(["--chip", C8.name, "--size", "25x40", "-o", str(dest),
                                     "--reference", str(EXAMPLES / "r8-uart.json")]))
            source = (dest / "report.html").read_text(encoding="utf-8")
            view = ReviewHTML()
            view.feed(source)
            self.assertEqual(len(view.rows), 64)
            self.assertEqual(sum(row["data-net"] == "1" for row, _ in view.rows), 18)
            self.assertEqual([cells[0:3] for _, cells in view.rows if "SWDIO" in cells], [["PA13", "46", "34"]])
            self.assertEqual([cells[0:3] for _, cells in view.rows if cells[0] == "VSSA"], [["VSSA", "12", "8"]])
            self.assertIn("未执行格式检查", source)
            self.assertIn("删除 C4", source)
            self.assertIn("C6", source)
            self.assertCountEqual(view.links, ["pin-map.csv", "parts.csv", "nets.csv",
                                               "verification.json", "peripheral-review.csv"])
            for href in view.links:
                self.assertTrue((dest / href).is_file())
            self.assertEqual(view.images, [])
            self.assertEqual(view.scripts, [])
            self.assertNotIn(str(dest), source)
            self.assertNotIn("<script>", html("<script>"))

    def test_missing_viewer_never_claims_an_image(self):
        with TemporaryDirectory() as temp:
            dest = Path(temp) / "failed"
            with self.assertRaises(Conflict) as caught:
                run(parser().parse_args(["--chip", C8.name, "--size", "25x40", "-o", str(dest),
                                         "--viewer-export", str(Path(temp) / "missing.mjs")]))
            self.assertEqual(caught.exception.issue["code"], "VIEWER_UNAVAILABLE")
            self.assertFalse(dest.exists())
