"""Thư mục nhận tệp (inbox): máy scan hoặc người dùng lưu tệp vào QLVB_Data/inbox, phần mềm tự nạp vào Bể chứa.
Chỉ nạp tệp đã 'đứng yên' (kích thước và thời điểm sửa không đổi qua 2 lượt quét) để không đọc tệp đang ghi dở.
Tệp trùng chuyển sang inbox/_trung, tệp lỗi sang inbox/_loi; không xóa tệp nào của người dùng."""
import logging
import os
import shutil
import threading

from ..core.paths import is_junk

log = logging.getLogger(__name__)

SKIP_DIRS = {"_trung", "_loi"}


class InboxWatcher(threading.Thread):
    def __init__(self, store, interval=5.0, on_import=None):
        super().__init__(daemon=True, name="inbox")
        self.store, self.interval, self.on_import = store, interval, on_import
        self.dir = os.path.join(store.root, "inbox")
        os.makedirs(self.dir, exist_ok=True)
        self.seen = {}
        self.stop_evt = threading.Event()
        self.last = {"added": 0, "duplicate": 0, "error": 0}

    def stop(self):
        self.stop_evt.set()

    def run(self):
        while not self.stop_evt.wait(self.interval):
            try:
                self.scan_once()
            except Exception:
                log.exception("Inbox lỗi")

    def _candidates(self):
        for dp, dn, fn in os.walk(self.dir):
            dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".")]
            for f in fn:
                if not is_junk(f):
                    yield os.path.join(dp, f)

    def scan_once(self, require_stable=True):
        os.makedirs(self.dir, exist_ok=True)
        now_seen, done = {}, []
        for p in self._candidates():
            try:
                st = os.stat(p)
            except OSError:
                continue
            sig = (st.st_size, st.st_mtime_ns)
            if st.st_size == 0:
                continue  # tệp rỗng: máy scan chưa ghi, hoặc bấm nhầm "New > Text Document"
            now_seen[p] = sig
            if require_stable and self.seen.get(p) != sig:
                continue  # chờ lượt sau để chắc tệp đã ghi xong
            if not self._unlocked(p):
                continue
            done.append(p)
        self.seen = {p: s for p, s in now_seen.items() if p not in done}
        added = 0
        for p in done:
            try:
                r = self.store.import_file(p, mode="MOVE")
            except Exception as e:
                log.warning("Inbox không nạp được %s: %s", p, e)
                r = {"status": "ERROR", "message": str(e)}
            if r["status"] == "ADDED":
                added += 1; self.last["added"] += 1
            elif r["status"] == "DUPLICATE":
                self._park(p, "_trung"); self.last["duplicate"] += 1
            elif r["status"] == "JUNK":
                pass
            else:
                self._park(p, "_loi"); self.last["error"] += 1
        self._cleanup_empty_dirs(os.path.dirname(p) for p in done)
        if added and self.on_import:
            self.on_import(added)
        return added

    @staticmethod
    def _unlocked(p):
        try:
            with open(p, "rb+"):
                return True
        except OSError:
            return False

    def _park(self, p, sub):
        if not os.path.exists(p):
            return
        d = os.path.join(self.dir, sub)
        os.makedirs(d, exist_ok=True)
        base, ext = os.path.splitext(os.path.basename(p))
        dst, i = os.path.join(d, base + ext), 1
        while os.path.exists(dst):
            dst = os.path.join(d, f"{base} ({i}){ext}"); i += 1
        shutil.move(p, dst)

    def _cleanup_empty_dirs(self, dirs):
        """Chỉ dọn thư mục con vừa được nạp hết tệp (không đụng thư mục trống máy scan vừa tạo để chuẩn bị ghi)."""
        root = os.path.normcase(os.path.abspath(self.dir))
        for d in sorted(set(dirs), key=len, reverse=True):
            d = os.path.abspath(d)
            while os.path.normcase(d) != root and os.path.normcase(d).startswith(root):
                try:
                    if os.listdir(d):
                        break
                    os.rmdir(d)
                except OSError:
                    break
                d = os.path.dirname(d)
