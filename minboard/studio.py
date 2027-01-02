"""单用户本机工作台。页面只提交板型、尺寸、接口参数和策略，生成与核验全部复用 minboard CLI。

只绑定随机的本机端口，不接收文件、命令、地址或输出路径。运行中的副本永远只有一份。
输出目录由启动者在终端指定，生成成功后才允许读取本会话登记过的报告或下载工程包。
"""

import argparse
import json
import re
import secrets
import sys
import threading
import time
import webbrowser
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from . import __version__
from .chips import C8, R8, Conflict
from .layout import dimensions
from .configuration import reference_for
from .migrate import example, validate, _unique_keys
from .pill.constraints import NOMINAL, limits
from .progress import listening

CHIPS = {"C8": C8, "R8": R8}
CORE = {"C8": (25, 40), "R8": (30, 40)}
FILES = {
    "inspection.html", "index.html", "report.html", "peripheral-review.csv", "plan.json", "verification.json", "manufacturing-check.json",
    "routing-review.json", "design-check.json", "pin-map.csv", "parts.csv", "nets.csv", "reference.json",
    "schematic.png", "pcb.png",
}
MIME = {".html": "text/html; charset=utf-8", ".csv": "text/csv; charset=utf-8",
        ".png": "image/png", ".json": "application/json; charset=utf-8"}


def options(form):
    """校验所有网页参数。浏览器中的提示与默认值不能替代服务端约束。"""
    keys = {"mode", "chip", "size", "search"}
    if (type(form) is not dict or form.keys()-{"interfaces"} != keys or
            any(type(form[k]) is not str for k in keys)):
        raise Conflict("FORM", "生成参数字段不完整。")
    mode, chip = form["mode"], form["chip"]
    if (chip not in CHIPS or mode not in ("classic", "core", "migrate", "pc0") or
            form["search"] not in ("first", "balanced", "thorough") or
            not re.fullmatch(r"\d{1,3}(?:\.\d{1,3})?x\d{1,3}(?:\.\d{1,3})?", form["size"], re.ASCII)):
        raise Conflict("FORM", "请选择支持的板型和型号，尺寸最多保留三位小数。")
    model = CHIPS[chip]
    if "interfaces" in form:
        if mode != "core" or type(form["interfaces"]) is not dict or set(form["interfaces"])-{"power", "swd", "gpio"}:
            raise Conflict("FORM", "仅核心板支持自定义接口。")
        cfg = dict(schema=1, target=model.name, **form["interfaces"])
        validate(reference_for(example(model), model, cfg, generated=True))
    size = dimensions(form["size"])
    args = ["--chip", model.name, "--size", form["size"]]
    if mode == "classic":
        spec = limits(model.name)
        for axis, key in zip(size, ("length_mm", "height_mm")):
            a, b = spec[key]
            if not a <= axis <= b:
                raise Conflict("CLASSIC_SIZE", f"板框超出 {model.name} 支持范围，请核对下方范围。")
        return [*args, "--profile", "classic-auto", "--search", form["search"]]
    if mode != "core" and (tuple(size) != CORE[chip] or chip != "C8"):
        raise Conflict("CORE_SIZE", "迁移演示使用 C8 默认尺寸。")
    if max(size) > 110 or size[0]*size[1] > 4100:
        raise Conflict("CORE_SIZE", "核心板最大边长 110 mm，面积上限 4100 mm²。")
    if mode in ("migrate", "pc0"):
        source = "r8-uart.json" if mode == "migrate" else "r8-require-pc0.json"
        examples = Path(__file__).resolve().parents[1] / "examples"
        args.extend(["--reference", str(examples / source), "--target-pins", str(examples / "pins-c8.csv")])
        if mode == "migrate":
            args.extend(["--peripheral-rules", str(examples / "c8-peripheral-rules.json")])
    return [*args, "--route", "--inspect"]


def owned_file(folder, name):
    """禁止目录穿越和符号链接。本次工作台不做本机目录浏览器。"""
    root = folder.resolve()
    where = folder / name
    if (not where.is_file() or folder.is_symlink() or where.is_symlink() or
            where.resolve() != root / name or not where.resolve().is_relative_to(root)):
        raise FileNotFoundError(name)
    return where


def project_zip(folder, project):
    """仅打包本工具已知的工程文件和报告，忽略后来放进目录的其他资料。"""
    rel = Path(project)
    if (rel.is_absolute() or len(rel.parts) != 2 or rel.parent.name != rel.stem or
            not re.fullmatch(r"[A-Za-z0-9.-]+\.eprj3", rel.name) or rel.stem in ("", ".", "..")):
        raise FileNotFoundError("未知工程")
    drawings = [rel, *(rel.parent / s for s in ("sch/Main/MCU.esch2", "sch/Main/Main.ecfg", "pcb/Layout.epcb2"))]
    files = [name for name in sorted(FILES | {"gerber.zip"}) if (folder / name).is_file()]
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        for name in [*drawings, *files]:
            path = owned_file(folder, name)
            archive.writestr(Path(name).as_posix(), path.read_bytes())
    return buf.getvalue()


class Studio:
    def __init__(self, root, eda, viewer):
        self.root, self.eda, self.viewer = root.resolve(), eda, viewer
        self.key = secrets.token_urlsafe(24)
        self.lock = threading.Lock()
        self.current, self.results = None, {}
        self.closing = False
        self.worker = None

    def start(self, form):
        args = options(form)
        with self.lock:
            if self.closing or (self.current and self.current["state"] == "running"):
                raise Conflict("BUSY", "已有任务在运行或正在退出，请稍候。")
            job = secrets.token_hex(5)
            folder = self.root / f"{form['mode']}-{form['chip']}-{job}"
            if folder.exists():
                raise Conflict("OUTPUT_EXISTS", "输出已存在，保留原目录。请重试。")
            self.current = dict(id=job, state="running", args=form, steps=[], since=time.monotonic())
            config = dict(schema=1, target=CHIPS[form["chip"]].name, **form["interfaces"]) if "interfaces" in form else None
            self.worker = threading.Thread(target=self.generate, args=(job, folder, args, config), daemon=False)
            self.worker.start()
            return job

    def event(self, stage, text):
        with self.lock:
            steps = self.current["steps"]
            steps.append(dict(stage=stage, text=text, second=int(time.monotonic()-self.current["since"])))

    def generate(self, job, folder, args, config):
        """只在后台线程调用同一套 run()，禁止拼 shell 命令。报告通过后记录白名单。"""
        from .__main__ import parser, run

        args.extend(["--out", str(folder), "--eda", self.eda])
        if self.viewer:
            args.extend(["--viewer-export", str(self.viewer)])
        try:
            with listening(self.event):
                params = parser().parse_args(args)
                if config is not None:
                    params.interface_data = config
                result = run(params)
            verified = json.loads((folder / "verification.json").read_bytes())
            if verified.get("drc") is not True or not verified["readback"]["ok"]:
                raise Conflict("NATIVE_CHECK", "没有收到原生检查通过的凭据。")
            native = verified["readback"]
            data = {k: native[k] for k in ("client", "channels", "pins", "nets", "pcb", "after_repour")}
            data["project"] = result["project"]
            data["inspection"] = (folder / "inspection.html").is_file()
            data["report"] = "report.html" if (folder / "report.html").is_file() else "index.html"
            if not (folder / data["report"]).is_file():
                raise Conflict("REPORT", "未找到本次生成的核对报告。")
            data["schematic"] = (folder / "schematic.png").is_file()
            data["routing"] = verified.get("routing_review")
            with self.lock:
                self.results[job] = folder, result["project"]
            outcome = dict(state="done", result=data)
        except Conflict as exc:
            outcome = dict(state="failed", error={k: exc.issue[k] for k in ("code", "message")})
        except Exception:
            # 页面不暴露绝对路径、终端堆栈或客户端内部字段。完整异常仅写到本机启动终端。
            import traceback
            traceback.print_exc()
            outcome = dict(state="failed", error=dict(code="INTERNAL", message="生成未完成，请查看启动终端。"))
        with self.lock:
            self.current.update(outcome, elapsed=int(time.monotonic()-self.current["since"]))

    def status(self):
        with self.lock:
            if not self.current:
                return {"state": "idle"}
            row = dict(self.current)
            row["steps"] = list(row["steps"])
            row.setdefault("elapsed", int(time.monotonic()-row["since"]))
            del row["since"]
            return row

    def result(self, job, filename):
        with self.lock:
            record = self.results.get(job)
        if not record:
            raise FileNotFoundError()
        folder, project = record
        if filename == "project.zip":
            return project_zip(folder, project), "application/zip"
        if filename not in FILES:
            raise FileNotFoundError()
        file = owned_file(folder, filename)
        return file.read_bytes(), MIME[file.suffix]


class Handler(BaseHTTPRequestHandler):
    """只处理当前启动的随机入口。校验 Host、同源 POST 与类型，拒绝其他站点代发任务。"""

    def __init__(self, *args, studio, **kwargs):
        self.ui = studio
        super().__init__(*args, **kwargs)

    def log_message(self, *args):
        pass  # 访问记录不输出随机入口。

    def answer(self, code, body, mime="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                         "connect-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:; "
                         "base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        if mime == "application/zip":
            self.send_header("Content-Disposition", 'attachment; filename="MinBoard-project.zip"')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def endpoint(self):
        host = f"127.0.0.1:{self.server.server_port}"
        prefix = "/" + self.ui.key + "/"
        if self.headers.get("Host") != host or not self.path.startswith(prefix):
            return None
        if self.command == "POST" and self.headers.get("Origin") != "http://" + host:
            return None
        return self.path[len(prefix):]

    def do_GET(self):
        endpoint = self.endpoint()
        if endpoint == "":
            page = Path(__file__).with_name("studio.html").read_text(encoding="utf-8")
            settings = {k: dict(model=m.name, package=m.package, classic=NOMINAL[m.name], core=CORE[k],
                                limits=limits(m.name)) for k, m in CHIPS.items()}
            html = page.replace("@@VERSION@@", __version__).replace("@@SETTINGS@@", json.dumps(settings))
            return self.answer(200, html.encode("utf-8"), "text/html; charset=utf-8")
        example = re.fullmatch(r"example/(c8|r8)-(top|bottom)\.png", endpoint or "")
        if example:
            image = Path(__file__).resolve().parents[1] / "docs" / "images" / ("minboard-" + example[0].split("/")[1])
            if image.is_file() and not image.is_symlink():
                return self.answer(200, image.read_bytes(), "image/png")
        if endpoint == "status":
            return self.answer(200, self.ui.status())
        match = re.fullmatch(r"output/([a-f0-9]{10})/([\w.-]+)", endpoint or "")
        if match:
            try:
                return self.answer(200, *self.ui.result(*match.groups()))
            except (OSError, ValueError, RuntimeError):
                pass
        self.answer(404, {"error": "无此结果。"})

    def do_POST(self):
        endpoint = self.endpoint()
        length = self.headers.get("Content-Length", "")
        if (endpoint not in ("generate", "stop") or self.headers.get_content_type() != "application/json" or
                not re.fullmatch("[0-9]{1,4}", length) or not 1 <= int(length) <= 2048 or
                self.headers.get("Transfer-Encoding")):
            return self.answer(403, {"error": "无效请求。"})
        try:
            self.connection.settimeout(5)
            form = json.loads(self.rfile.read(int(length)), object_pairs_hook=_unique_keys)
            if endpoint == "generate":
                return self.answer(202, {"job": self.ui.start(form)})
            with self.ui.lock:
                if self.ui.current and self.ui.current["state"] == "running":
                    return self.answer(409, {"error": "工程仍在生成，请在核验结束后退出。"})
                self.ui.closing = True
            self.answer(200, {"stopped": True})
            self.server.shutdown()
        except Conflict as exc:
            self.answer(409 if exc.issue["code"] == "BUSY" else 400, exc.issue)
        except (ValueError, OSError, RecursionError):
            self.answer(400, {"error": "无效参数。"})


def serve(ui):
    """固定本机接口，端口由系统分配，不占用其他 EDA 服务或用户工作台。"""
    return ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, studio=ui))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="minboard studio", description="本机生成与审阅工作台")
    ap.add_argument("--out", type=Path, default=Path("outputs/MinBoard"))
    ap.add_argument("--eda", default="lceda-pro")
    ap.add_argument("--viewer-export", type=Path, help="已核对的 EasyEDA Viewer scripts/export.mjs")
    ap.add_argument("--no-browser", action="store_true", help="只显示本机链接")
    args = ap.parse_args(argv)
    ui = Studio(args.out, args.eda, args.viewer_export)
    with serve(ui) as server:
        url = f"http://127.0.0.1:{server.server_port}/{ui.key}/"
        print(f"MinBoard {__version__}  本次结果位于 {ui.root}", flush=True)
        print("仅供本机使用。保持本终端开启，完成后点击退出或按 Ctrl+C。", flush=True)
        print(url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if ui.worker and ui.worker.is_alive():
                print("等待已开始的离线会话安全结束。", file=sys.stderr)
                ui.worker.join()
    return 0
