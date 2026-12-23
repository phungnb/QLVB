"""Ngữ cảnh dùng chung cho các route: kho, hàng đợi tác vụ, tiến trình OCR và inbox."""
import os
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import Request

from ..services.store import Store
from .jobs import Jobs


@dataclass
class AppContext:
    store: Store
    token: str
    ocr: Optional[Any] = None
    inbox: Optional[Any] = None
    jobs: Jobs = field(default_factory=Jobs)
    allowed_hosts: Optional[set] = None

    def kick_ocr(self):
        if self.ocr:
            self.ocr.wake.set()

    def import_paths(self, paths, mode="COPY", folder_id=None):
        """Nạp danh sách tệp/thư mục trong một tác vụ nền; trả về job để giao diện theo dõi."""
        store = self.store

        def run(progress):
            files = []
            for p in paths:
                if os.path.isdir(p):
                    for dp, _dn, fn in os.walk(p):
                        files += [os.path.join(dp, f) for f in fn]
                else:
                    files.append(p)
            out = {"ADDED": 0, "DUPLICATE": 0, "JUNK": 0, "ERROR": 0, "errors": []}
            for i, p in enumerate(files, 1):
                try:
                    r = store.import_file(p, mode=mode, folder_id=folder_id)
                except Exception as e:
                    r = {"status": "ERROR", "message": str(e), "path": p}
                out[r["status"]] += 1
                if r["status"] == "ERROR":
                    out["errors"].append({"path": p, "message": r.get("message")})
                progress(i, len(files))
            self.kick_ocr()
            return out
        return self.jobs.start("import", run)


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx
