"""本机工作台与 CLI 复用参数、输出文件及会话边界的回归。测试不调用 EDA。"""

from contextlib import contextmanager
from http.client import HTTPConnection
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import unittest
import zipfile

from minboard.chips import Conflict
from minboard.studio import Studio, options, project_zip, serve

DEFAULT = dict(mode="classic", chip="C8", size="53.34x22.86", search="balanced")


@contextmanager
def loopback():
    """只用系统分配的回环端口。即使测试中断也等待线程退出。"""
    with tempfile.TemporaryDirectory() as tmp:
        ui = Studio(Path(tmp), "not-used", None)
        with serve(ui) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                host = f"127.0.0.1:{server.server_port}"

                def fetch(endpoint, data=None, origin=None, path=None, host_header=None):
                    client = HTTPConnection(host, timeout=10)
                    try:
                        headers = {"Content-Type": "application/json", "Origin": origin or "http://"+host,
                                   "Host": host_header or host}
                        client.request("GET" if data is None else "POST",
                                       path or f"/{ui.key}/{endpoint}",
                                       None if data is None else json.dumps(data), headers)
                        res = client.getresponse()
                        return res.status, res.read()
                    finally:
                        client.close()

                yield ui, fetch
            finally:
                if ui.worker:
                    ui.worker.join(10)
                server.shutdown()
                thread.join(10)


class StudioTests(unittest.TestCase):
    def test_form_only_accepts_supported_fields(self):
        self.assertIn("classic-auto", options(DEFAULT))
        self.assertIn("--route", options(dict(DEFAULT, mode="core", size="25x40")))
        for bad in (dict(out="unknown"), dict(eda="unknown"), dict(chip="C8;"), dict(chip="R8"),
                    dict(mode="migrate", chip="R8", size="30x40"), dict(size="22x0"), dict(size="-53x22"),
                    dict(size="55x23.2345"), dict(search=True), dict(mode="core", size="111x41")):
            with self.subTest(bad=bad), self.assertRaises(Conflict):
                options(dict(DEFAULT, **bad))

    def test_rejected_migration_has_no_project(self):
        with loopback() as (ui, request):
            status, body = request("")
            self.assertEqual(status, 200)
            self.assertNotIn(b"@@", body)
            self.assertEqual(request("generate", dict(DEFAULT, mode="pc0", size="25x40"))[0], 202)
            ui.worker.join(10)
            status, body = request("status")
            job = json.loads(body)
            self.assertEqual(job["state"], "failed")
            self.assertEqual(job["error"]["code"], "SIGNAL_UNAVAILABLE")
            self.assertIn("VSSA", job["error"]["message"])
            self.assertFalse(list(ui.root.iterdir()))
            self.assertNotIn(str(ui.root), str(job))
            self.assertEqual(request(f"output/{job['id']}/project.zip")[0], 404)

    def test_origin_token_and_busy_guard(self):
        with loopback() as (ui, request):
            self.assertEqual(request("", path="/")[0], 404)
            self.assertEqual(request("status", host_header="example.invalid")[0], 404)
            self.assertEqual(request("generate", DEFAULT, origin="https://example.invalid")[0], 403)
            self.assertEqual(request("generate", dict(DEFAULT, command="invalid"))[0], 400)
            self.assertIsNone(ui.worker)
            ui.current = {"state": "running"}
            self.assertEqual(request("generate", DEFAULT)[0], 409)
            self.assertEqual(request("stop", {})[0], 409)
            self.assertEqual(request("output/0123456789/../file")[0], 404)

    def test_project_package_excludes_unknown_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = "Classic-X/Classic-X.eprj3"
            files = [project, "Classic-X/sch/Main/MCU.esch2", "Classic-X/sch/Main/Main.ecfg",
                     "Classic-X/pcb/Layout.epcb2", "verification.json", "index.html"]
            for name in [*files, "Classic-X/note.txt", "note.txt"]:
                dest = root/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(name, encoding="utf-8")
            with zipfile.ZipFile(BytesIO(project_zip(root, project))) as archive:
                self.assertEqual(sorted(archive.namelist()), sorted(files))
                self.assertEqual(archive.read(project).decode("utf-8"), project)
            with self.assertRaises(FileNotFoundError):
                project_zip(root, "../x.eprj3")
