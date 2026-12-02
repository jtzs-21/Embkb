"""请求范围内的实际调用/用量计数；缺少供应商用量时保留未知。"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import threading

_current = ContextVar("embkb_usage",default=None)


@dataclass
class Usage:
    counts: dict = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self,name,value=1):
        with self.lock:
            self.counts[name] = self.counts.get(name,0)+value

    def snapshot(self):
        with self.lock:
            values = dict(self.counts)
        calls = values.get("model_requests",0)
        complete = values.get("model_responses_with_usage",0) == calls
        values["model_usage_complete"] = complete
        if not values.get("model_responses_with_usage"):
            values["model_input_tokens"] = values["model_output_tokens"] = None
        return values


@contextmanager
def usage_scope(usage):
    token = _current.set(usage)
    try:
        yield
    finally:
        _current.reset(token)


def record(name,value=1):
    usage = _current.get()
    if usage is not None: usage.add(name,value)


def model_usage(metadata):
    if metadata:
        record("model_responses_with_usage")
        record("model_input_tokens",metadata.get("input_tokens",0))
        record("model_output_tokens",metadata.get("output_tokens",0))
