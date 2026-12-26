"""Thư mục: tạo, đổi tên, xóa, độ sâu, bể chứa."""
import os

from ..constants import MAX_DEPTH, POOL_DIR, SECRECY
from ..core.paths import MAX_FULL_PATH, folder_dirname
from ..core.vnnorm import norm
from ..errors import QlvbError


class FolderMixin:
    def _ensure_pool(self):
        with self.lock, self.tx():
            if not self.q1("SELECT id FROM folders WHERE is_pool=1"):
                self.db.execute("INSERT INTO folders(name,rel_dir,is_pool,sort_order) VALUES('Bể chứa',?,1,-1)", (POOL_DIR,))
        os.makedirs(os.path.join(self.vault, POOL_DIR), exist_ok=True)

    @property
    def pool_id(self):
        return self.q1("SELECT id FROM folders WHERE is_pool=1")["id"]

    def folder(self, fid):
        f = self.q1("SELECT * FROM folders WHERE id=?", (fid,))
        if not f:
            raise QlvbError("Không tìm thấy thư mục")
        return f

    def folder_depth(self, fid):
        d = 0
        while fid:
            d += 1
            fid = self.folder(fid)["parent_id"]
        return d

    def list_folders(self):
        with self.lock:
            rows = self.q("""SELECT f.*, (SELECT count(*) FROM documents d WHERE d.folder_id=f.id AND d.is_deleted=0) AS n
                             FROM folders f ORDER BY is_pool DESC, sort_order, name""")
        return rows

    def create_folder(self, name, parent_id=None):
        name = (name or "").strip()
        if not name:
            raise QlvbError("Tên thư mục trống")
        with self.lock:
            if parent_id:
                p = self.folder(parent_id)
                if p["is_pool"]:
                    raise QlvbError("Không tạo thư mục con trong Bể chứa")
                if self.folder_depth(parent_id) >= MAX_DEPTH:
                    raise QlvbError(f"Tối đa {MAX_DEPTH} cấp thư mục")
                base = p["rel_dir"]
            else:
                base = ""
            self._check_unique_name(name, parent_id)
            order = (self.q1("SELECT coalesce(max(sort_order),0)+1 AS o FROM folders WHERE coalesce(parent_id,0)=?",
                             (parent_id or 0,))["o"])
            dirname = folder_dirname(name, order)
            rel = f"{base}/{dirname}" if base else dirname
            if len(os.path.join(self.vault, rel)) > MAX_FULL_PATH - 60:
                raise QlvbError("Đường dẫn thư mục quá dài, hãy đặt tên ngắn hơn")
            with self.tx():
                cur = self.db.execute("INSERT INTO folders(parent_id,name,rel_dir,sort_order) VALUES(?,?,?,?)",
                                      (parent_id, name, rel, order))
                self.audit("FOLDER_CREATE", name=name, rel_dir=rel)
            os.makedirs(os.path.join(self.vault, *rel.split("/")), exist_ok=True)
            return cur.lastrowid

    def _check_unique_name(self, name, parent_id, exclude_id=None):
        key = norm(name).strip()
        for r in self.q("SELECT id, name FROM folders WHERE coalesce(parent_id,0)=? AND is_pool=0", (parent_id or 0,)):
            if r["id"] != exclude_id and norm(r["name"]).strip() == key:
                raise QlvbError(f"Đã có thư mục “{r['name']}” ở cùng cấp")

    def rename_folder(self, fid, new_name):
        new_name = (new_name or "").strip()
        if not new_name:
            raise QlvbError("Tên thư mục trống")
        with self.lock:
            f = self.folder(fid)
            if f["is_pool"]:
                raise QlvbError("Không đổi tên Bể chứa")
            self._check_unique_name(new_name, f["parent_id"], exclude_id=fid)
            parent_rel = f["rel_dir"].rsplit("/", 1)[0] if "/" in f["rel_dir"] else ""
            new_dir = folder_dirname(new_name, f["sort_order"])
            new_rel = f"{parent_rel}/{new_dir}" if parent_rel else new_dir
            old_rel = f["rel_dir"]
            if new_rel == old_rel:
                with self.tx():
                    self.db.execute("UPDATE folders SET name=? WHERE id=?", (new_name, fid))
                return
            if self.q1("SELECT id FROM folders WHERE rel_dir=?", (new_rel,)):
                raise QlvbError("Trùng tên thư mục")
            src = os.path.join(self.vault, *old_rel.split("/"))
            dst = os.path.join(self.vault, *new_rel.split("/"))
            with self.tx():
                self.db.execute("INSERT INTO pending_ops(op,file_id,src,dst) VALUES('MOVE_DIR',?,?,?)", (fid, old_rel, new_rel))
            os.makedirs(src, exist_ok=True)
            try:
                os.replace(src, dst)
            except OSError:
                with self.tx():
                    self.db.execute("DELETE FROM pending_ops WHERE op='MOVE_DIR' AND file_id=?", (fid,))
                raise QlvbError("Không đổi tên được: có tệp trong thư mục đang mở (Word, Excel, PDF) hoặc thư mục "
                                "đang mở trong Explorer. Hãy đóng lại rồi thử lại.")
            with self.tx():
                self._apply_dir_rename(old_rel, new_rel)
                self.db.execute("UPDATE folders SET name=? WHERE id=?", (new_name, fid))
                self.db.execute("DELETE FROM pending_ops WHERE op='MOVE_DIR' AND file_id=?", (fid,))
                self.audit("FOLDER_RENAME", old=old_rel, new=new_rel)

    def _apply_dir_rename(self, old_rel, new_rel):
        n = len(old_rel)
        self.db.execute("UPDATE folders SET rel_dir=?||substr(rel_dir,?) WHERE rel_dir=? OR rel_dir LIKE ?",
                        (new_rel, n + 1, old_rel, old_rel + "/%"))
        self.db.execute("UPDATE files SET rel_path=?||substr(rel_path,?) WHERE rel_path LIKE ?",
                        (new_rel, n + 1, old_rel + "/%"))

    def delete_folder(self, fid):
        with self.lock:
            f = self.folder(fid)
            if f["is_pool"]:
                raise QlvbError("Không xóa được Bể chứa")
            if self.q1("SELECT id FROM folders WHERE parent_id=?", (fid,)):
                raise QlvbError("Thư mục còn thư mục con")
            if self.q1("SELECT id FROM documents WHERE folder_id=?", (fid,)):
                raise QlvbError("Thư mục còn văn bản (kể cả trong thùng rác)")
            with self.tx():
                self.db.execute("DELETE FROM routing_rules WHERE folder_id=?", (fid,))
                self.db.execute("DELETE FROM folders WHERE id=?", (fid,))
                self.audit("FOLDER_DELETE", rel_dir=f["rel_dir"])
            try:
                os.rmdir(os.path.join(self.vault, *f["rel_dir"].split("/")))
            except OSError:
                pass

    def set_folder_secrecy(self, fid, secrecy):
        """Đặt nhãn độ mật cho thư mục ('' = kế thừa thư mục cha). Văn bản trong thư mục
        chưa đặt riêng sẽ theo nhãn này. Đây là nhãn phân loại, không mã hóa tệp."""
        secrecy = (secrecy or "").strip()
        if secrecy and secrecy not in SECRECY:
            raise QlvbError("Độ mật không hợp lệ (chọn một trong: " + ", ".join(SECRECY.values()) + ", hoặc để kế thừa)")
        with self.lock:
            f = self.folder(fid)
            if f["is_pool"]:
                raise QlvbError("Không đặt độ mật cho Bể chứa")
            old = f.get("secrecy") or ""
            if old == secrecy:
                return
            with self.tx():
                self.db.execute("UPDATE folders SET secrecy=? WHERE id=?", (secrecy, fid))
                self.audit("SECRECY_CHANGE", None, folder_id=fid, folder=f["name"], old=old, new=secrecy)

    def effective_secrecy(self, doc):
        """Độ mật thực tế của văn bản: nhãn riêng của văn bản, không có thì leo cây thư mục
        lấy nhãn của thư mục cha gần nhất có đặt, cuối cùng là Không mật."""
        if doc.get("secrecy"):
            return doc["secrecy"]
        fid = doc.get("folder_id")
        seen = set()
        while fid and fid not in seen:
            seen.add(fid)
            f = self.q1("SELECT parent_id, secrecy FROM folders WHERE id=?", (fid,))
            if not f:
                break
            if f.get("secrecy"):
                return f["secrecy"]
            fid = f["parent_id"]
        return "KHONG_MAT"

    def subfolder_ids(self, fid):
        f = self.folder(fid)
        return [r["id"] for r in self.q("SELECT id FROM folders WHERE rel_dir=? OR rel_dir LIKE ?",
                                        (f["rel_dir"], f["rel_dir"] + "/%"))]
