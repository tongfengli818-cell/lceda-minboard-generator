"""读取完整生成流程所用的本机版本，不打开工程，不启动布线或写入配置。"""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

from . import __version__
from .chips import Conflict
from .eda_cli import cli_version


def probe(exe):
    """逐项返回可操作的检查结果。依赖存在不代表板件已经通过 DRC。"""
    checks = []

    def add(name, ok, detail, fix):
        checks.append({"name": name, "ok": bool(ok), "version": detail, "help": "" if ok else fix})

    add("Python", sys.version_info >= (3, 10), sys.version.split()[0], "请使用 Python 3.12。")
    shell = shutil.which("pwsh")
    try:
        if not shell:
            raise OSError
        proc = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                               "[Console]::Write($PSVersionTable.PSVersion.ToString())"],
                              timeout=15, capture_output=True, check=False)
        match = re.fullmatch(r"(\d+)\.(\d+)\..+", proc.stdout.decode("ascii").strip())
        if proc.returncode or not match:
            raise OSError
        ok = (int(match[1]),int(match[2])) >= (7,2)
        version = match[0]
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        ok, version = False, None
    add("PowerShell", ok, version, "需要 7.2+，请确认可以运行 pwsh。")
    try:
        import shapely
        import numpy

        add("Shapely", shapely.__version__.startswith("2.") and hasattr(shapely,"get_parts"),
            shapely.__version__, "请在同一 Python 环境安装 Shapely 2。")
        add("NumPy", tuple(map(int, numpy.__version__.split(".")[:2])) >= (1,23), numpy.__version__,
            "请按 requirements-classic.txt 安装依赖。")
    except (ImportError, OSError, AttributeError, ValueError):
        add("Shapely / NumPy", False, None, "请给运行本命令的 Python 安装 requirements-classic.txt 中的依赖。")
    try:
        add("lceda-pro", True, cli_version(exe), "")
    except Conflict:
        add("lceda-pro", False, None, "安装嘉立创 EDA 专业版 CLI，或传入 --eda 指向程序。")
    root = Path(__file__).resolve().parent
    files = ["pill/ClassicRouter.cs", "pill/BundleRouter.cs", "pill/solve.ps1", "pill/r02_rules.json",
             "readback.js", "studio.html", "pill/inspection.html", "report.html", "pill/guide.html",
             "../examples/r8-uart.json", "../examples/r8-require-pc0.json", "../examples/pins-c8.csv",
             "../examples/c8-peripheral-rules.json"]
    files += [f"../docs/images/minboard-{t}-{side}.png" for t in ("c8","r8") for side in ("top","bottom")]
    missing = [f for f in files if not (root/f).is_file()]
    add("MinBoard", not missing, __version__, "请完整解压源码，缺少 " + "、".join(missing))
    return {"ok": all(c["ok"] for c in checks), "stage": "environment", "checks": checks}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="minboard doctor", description="检查标准工作台和自动布线所需环境")
    ap.add_argument("--eda", default="lceda-pro")
    ap.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = ap.parse_args(argv)
    report = probe(args.eda)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for item in report["checks"]:
            print("通过" if item["ok"] else "缺项", item["name"], item["version"] or "", item["help"])
        print("以上只检查运行环境。实际生成时还会重开工程并执行原生检查。")
    return 0 if report["ok"] else 2
