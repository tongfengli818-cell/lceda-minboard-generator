"""调用已安装的嘉立创 EDA CLI 严格检查文件，不打开窗口或切换工程模式。"""

import json
from pathlib import Path
import re
import subprocess

from .chips import Conflict


def invoke(exe, *args):
    """参数按数组传递，含空格和中文的目录也无需经 shell 二次解析。"""
    try:
        proc = subprocess.run([str(exe), *args], timeout=60, capture_output=True, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Conflict("EDA_UNAVAILABLE", "未能运行嘉立创 EDA CLI，请核对 --eda 路径与客户端。") from exc
    return proc


def checked_result(proc, name):
    """部分版本即使有结构错误也返回退出码 0，必须检查内外两级结果和错误数。"""
    try:
        result = json.loads(proc.stdout)
        value = result["value"]
        summary = value["summary"]
        counts = {key: summary[key] for key in ("error", "warning", "info")}
        valid = (all(type(n) is int and n >= 0 for n in counts.values())
                 and proc.returncode == 0 and result["ok"] is True and value["ok"] is True
                 and counts["error"] == 0)
        problems = [{"code": p["code"], "severity": p["severity"], "message": p["message"]}
                    for p in value["problems"]]
        if any(p["severity"] == "error" for p in problems):
            valid = False
        if valid:
            return {"file": name, "counts": counts, "problems": problems}
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise Conflict("EDA_RESULT", f"{name} 的 CLI 返回结构无法确认，停止生成。") from exc
    raise Conflict("EDA_FORMAT", f"{name} 未通过嘉立创 EDA 严格格式检查。", file=name,
                   counts=counts, problems=problems[:5])


def cli_version(exe):
    """取实际安装的 CLI 版本，供文件检查及编辑器回读共用。"""
    version = invoke(exe, "--help")
    match = re.search(rb"(?:JLCEDA|EasyEDA) Pro ([0-9a-zA-Z.\-]+)", version.stdout)
    if version.returncode or not match:
        raise Conflict("EDA_VERSION", "未能确认嘉立创 EDA CLI 的版本。")
    return match.group(1).decode("ascii")


def validate(index: Path, exe):
    """按实际工程的两个文件逐项检查。保留提示，明确区别于 ERC、DRC 与客户端重开。"""
    if not exe:
        return {"executed": False, "files": []}
    version = cli_version(exe)
    reports = []
    for relative in ("sch/Main/MCU.esch2", "pcb/Layout.epcb2"):
        file = index.parent / relative
        response = invoke(exe, "format", "validate", "--file", str(file.resolve()))
        reports.append(checked_result(response, relative))
    return {"executed": True, "version": version, "files": reports}
