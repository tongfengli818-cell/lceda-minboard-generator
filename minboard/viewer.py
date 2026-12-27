"""可选的工程实图导出，仅使用用户明确指定的 EasyEDA Viewer 官方导出脚本。"""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .chips import Conflict


def export_images(index: Path, script: Path | None):
    """将新工程的独立副本交给本地只读查看器，返回其原始 PNG，不绘制替代图。"""
    if script is None:
        return {}
    node = shutil.which("node")
    if not node or not script.is_file():
        raise Conflict("VIEWER_UNAVAILABLE", "找不到 Node.js 或指定的 Viewer 导出脚本。")
    try:
        with TemporaryDirectory(prefix="render-", dir=index.parent.parent) as scratch:
            root = Path(scratch)
            project = shutil.copytree(index.parent, root / index.parent.name)
            dest = root / "export"
            proc = subprocess.run([node, str(script.resolve()), str(project), "--all",
                                   "--width", "1800", "--out-dir", str(dest)],
                                  capture_output=True, timeout=110, check=False)
            if proc.returncode:
                raise Conflict("VIEWER_FAILED", "官方查看器导出失败，请检查浏览器、脚本与 dist/index.html。")
            images = {}
            for label, filename in (("原理图", "01-MCU.png"), ("PCB 预布局", "02-Layout.png")):
                data = (dest / filename).read_bytes()
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise Conflict("VIEWER_FAILED", f"{label} 导出文件不是 PNG。")
                images[label] = data
            return images
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Conflict("VIEWER_FAILED", "查看器超时或未返回预期的两张工程实图。") from exc
