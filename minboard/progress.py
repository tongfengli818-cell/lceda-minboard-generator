"""CLI、工作台共用的阶段通知。只报告已经开始的步骤，不按时间猜测完成百分比。"""

from contextlib import contextmanager
from contextvars import ContextVar

_listener = ContextVar("minboard_listener", default=None)


@contextmanager
def listening(callback):
    token = _listener.set(callback)
    try:
        yield
    finally:
        _listener.reset(token)


def progress(stage, text):
    """默认静默，保证 CLI 标准输出仍只有最终一行 JSON。"""
    callback = _listener.get()
    if callback is not None:
        callback(stage, text)
