"""Bộ công cụ đóng vai người dùng: gọi đúng các API mà giao diện gọi, kèm kiểm tra bất biến của kho.

Nguyên tắc đánh giá một tình huống:
- Không bao giờ được trả lỗi 500 (lỗi không mong đợi). Thao tác sai phải nhận thông báo tiếng Việt (HTTP 4xx).
- Không mất tệp: mỗi văn bản chưa xóa vĩnh viễn phải có tệp hiện hành tồn tại trên đĩa.
- Tên tệp trong kho hợp lệ trên Windows và đường dẫn đầy đủ không quá 218 ký tự (giới hạn Excel).
"""
import os
import re
import time

from fastapi.testclient import TestClient

from qlvb.api.app import create_app
from qlvb.core.paths import MAX_FULL_PATH

TOKEN = "tok"
H = {"X-QLVB-Token": TOKEN}
WIN_FORBIDDEN = re.compile(r'[<>:"|?*\x00-\x1f]')
WIN_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


class User:
    """Một người dùng ngồi trước giao diện. Mỗi phương thức tương ứng một thao tác trên màn hình."""

    def __init__(self, store):
        self.store = store
        self.app = create_app(store, TOKEN, allowed_hosts={"testserver"})
        self.c = TestClient(self.app, raise_server_exceptions=False)

    # -------- gọi API thô
    def get(self, url, **kw):
        return self.c.get("/api" + url, headers=H, **kw)

    def post(self, url, json=None, **kw):
        return self.c.post("/api" + url, headers=H, json=json, **kw)

    def patch(self, url, json=None):
        return self.c.patch("/api" + url, headers=H, json=json)

    def delete(self, url):
        return self.c.delete("/api" + url, headers=H)

    def wait(self, job, timeout=30):
        jid = job["id"] if isinstance(job, dict) else job
        end = time.time() + timeout
        while time.time() < end:
            j = self.get(f"/jobs/{jid}").json()
            if j["status"] != "RUNNING":
                return j
            time.sleep(0.03)
        raise AssertionError("Tác vụ nền bị treo")

    # -------- thao tác người dùng
    def import_paths(self, *paths, folder_id=None, mode="COPY"):
        r = self.post("/import", {"paths": [str(p) for p in paths], "mode": mode, "folder_id": folder_id})
        assert r.status_code == 200, r.text
        return self.wait(r.json())

    def upload(self, name, data, folder_id=None):
        files = {"files": (name, data, "application/octet-stream")}
        r = self.c.post("/api/upload", headers=H, files=files, data={"folder_id": folder_id} if folder_id else None)
        assert r.status_code == 200, r.text
        return self.wait(r.json())

    def docs(self, **params):
        r = self.get("/docs", params=params)
        assert r.status_code == 200, r.text
        return r.json()

    def doc(self, doc_id):
        return self.get(f"/docs/{doc_id}").json()

    def new_folder(self, name, parent_id=None):
        return self.post("/folders", {"name": name, "parent_id": parent_id})

    def edit(self, ids, **fields):
        return self.patch("/docs", {"ids": list(ids), "fields": fields})

    def state(self):
        return self.get("/state").json()


def assert_no_500(resp):
    assert resp.status_code < 500, f"Lỗi không mong đợi {resp.status_code}: {resp.text[:300]}"
    if resp.status_code >= 400:
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        msg = body.get("error") or body.get("detail")
        assert msg, "Lỗi phải kèm thông báo cho người dùng"


def check_invariants(store):
    """Kiểm tra sức khỏe kho sau mỗi tình huống."""
    with store.lock:
        rows = store.q("""SELECT d.id, d.stt, d.is_deleted, f.rel_path, f.ext_path FROM documents d
                          LEFT JOIN files f ON f.id=d.current_file_id""")
        stts = [r["stt"] for r in rows]
        assert len(stts) == len(set(stts)), "STT bị trùng"
        for r in rows:
            assert r["rel_path"] or r["ext_path"], f"Văn bản {r['stt']} không có tệp"
            p = store.abs_path(r)
            assert os.path.isfile(p), f"Mất tệp của văn bản {r['stt']}: {p}"
            if r["rel_path"]:
                assert len(p) <= MAX_FULL_PATH, f"Đường dẫn quá dài ({len(p)}): {p}"
                for part in r["rel_path"].split("/"):
                    assert not WIN_FORBIDDEN.search(part), f"Tên có ký tự Windows cấm: {part}"
                    assert os.path.splitext(part)[0].lower() not in WIN_RESERVED, f"Tên trùng tên hệ thống: {part}"
                    assert not part.endswith((" ", ".")), f"Tên kết thúc bằng dấu cách/chấm: {part!r}"
        assert not store.q("SELECT * FROM pending_ops"), "Còn thao tác dở dang"
        assert store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
