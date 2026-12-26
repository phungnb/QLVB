"""Tác vụ nền (nạp nhiều tệp, quét, sao lưu, đối soát) có tiến độ để giao diện hỏi định kỳ."""
import logging
import threading
import time
import uuid

log = logging.getLogger(__name__)
KEEP_FINISHED_SECONDS = 600


class Jobs:
    def __init__(self):
        self.jobs, self.lock = {}, threading.Lock()

    def start(self, kind, fn):
        jid = uuid.uuid4().hex[:10]
        job = {"id": jid, "kind": kind, "status": "RUNNING", "done": 0, "total": 0, "result": None, "error": None,
               "started": time.time()}
        with self.lock:
            self.jobs[jid] = job

        def progress(d, t):
            job["done"], job["total"] = d, t

        def run():
            try:
                job["result"] = fn(progress)
                job["status"] = "DONE"
            except Exception as e:
                job["status"], job["error"] = "FAILED", str(e)
                log.exception("Tác vụ %s (%s) lỗi", kind, jid)
        threading.Thread(target=run, daemon=True, name=f"job-{kind}").start()
        return job

    def get(self, jid):
        for j in self.active():
            if j["id"] == jid:
                return j
        return None

    def active(self):
        now = time.time()
        with self.lock:
            for k in [k for k, j in self.jobs.items()
                      if j["status"] != "RUNNING" and now - j["started"] > KEEP_FINISHED_SECONDS]:
                del self.jobs[k]
            return list(self.jobs.values())
