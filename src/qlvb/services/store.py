"""Store: điểm truy cập duy nhất tới kho (DB + thư mục vault).

Nguyên tắc:
- DB là nguồn sự thật về nghiệp vụ; đĩa là nguồn sự thật về nội dung tệp. Reconciler đối soát hai bên.
- Mọi di chuyển tệp trong kho đi qua pending_ops: ghi ý định -> đổi chỗ trên đĩa -> cập nhật DB + xóa ý định
  trong một giao dịch. Khởi động lại sẽ hoàn tất hoặc hủy thao tác dở dang (recover_pending).
- STT cấp một lần khi nạp, không bao giờ đổi hay dùng lại.
- Mọi truy cập DB đi qua self.lock (một kết nối SQLite dùng chung giữa luồng API, OCR, inbox).
"""
import json
import os
import threading

from ..constants import FTS_VERSION, TRASH_DIR
from ..core import db as dbm
from ..core.paths import warn_location
from .audit import AuditMixin
from .documents import DocumentMixin
from .folders import FolderMixin
from .lifecycle import LifecycleMixin
from .pool import PoolMixin
from .routing import RoutingMixin
from .search import SearchMixin
from .undo import UndoMixin


class Store(FolderMixin, DocumentMixin, RoutingMixin, LifecycleMixin, SearchMixin, PoolMixin, AuditMixin, UndoMixin):
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.vault = os.path.join(self.root, "vault")
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.vault, exist_ok=True)
        os.makedirs(self.data, exist_ok=True)
        os.makedirs(os.path.join(self.vault, TRASH_DIR), exist_ok=True)
        self.lock = threading.RLock()
        self._undoing = False  # đang hoàn tác: thao tác ngược không tự ghi mục hoàn tác mới
        self._no_undo = False  # thao tác tự động (định tuyến khi nạp): không ghi mục hoàn tác
        self.db = dbm.connect(os.path.join(self.data, "vault.db"))
        dbm.init(self.db)
        self._ensure_pool()
        self.location_warning = warn_location(self.root)
        self.recover_pending()
        self._upgrade_index()

    def _upgrade_index(self):
        """Lập lại chỉ mục khi cách lập chỉ mục thay đổi giữa các phiên bản (không mất dữ liệu)."""
        with self.lock:
            cur = (self.q1("SELECT value FROM meta WHERE key='fts_version'") or {}).get("value")
            if cur != FTS_VERSION:
                self.reindex_all()
                with self.tx():
                    self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('fts_version',?)", (FTS_VERSION,))

    def tx(self):
        return dbm.Tx(self.db)

    # Một kết nối SQLite dùng chung cho mọi luồng: đọc cũng phải giữ khóa,
    # nếu không con trỏ của luồng khác chen vào và fetchone() trả None giữa chừng.
    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def q1(self, sql, args=()):
        with self.lock:
            r = self.db.execute(sql, args).fetchone()
        return dict(r) if r else None

    def audit(self, action, document_id=None, **detail):
        self.db.execute("INSERT INTO audit_logs(document_id,action,detail) VALUES(?,?,?)",
                        (document_id, action, json.dumps(detail, ensure_ascii=False) if detail else None))

    def abs_path(self, f):
        if f.get("ext_path"):
            return f["ext_path"]
        return os.path.join(self.vault, *f["rel_path"].split("/"))

    def close(self):
        with self.lock:
            self.db.close()
