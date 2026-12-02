"""合并同时到达的相同阻塞请求，成功后由调用方缓存，失败不缓存。"""

from concurrent.futures import Future
import threading


class SingleFlight:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = {}

    def run(self,key,call,on_shared=None):
        with self.lock:
            future = self.pending.get(key)
            owner = future is None
            if owner:
                future = Future()
                self.pending[key] = future
        if not owner:
            if on_shared: on_shared()
            return future.result()
        try:
            result = call()
            future.set_result(result)
            return result
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                self.pending.pop(key,None)
