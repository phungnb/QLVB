"""Thư mục: tạo, đổi tên, xóa, độ sâu, bể chứa, cây thư mục mẫu theo năm."""
import datetime
import json
import os
import re

from ..constants import MAX_DEPTH, POOL_DIR, SECRECY
from ..core.paths import MAX_FULL_PATH, folder_dirname
from ..core.vnnorm import norm
from ..errors import QlvbError

# Mẫu cây thư mục mặc định: mỗi dòng một đường dẫn, {year} thay bằng năm khi tạo.
DEFAULT_FOLDER_TEMPLATE = [
    "{year}/01. Đảng ủy",
    "{year}/02. Chính quyền",
    "{year}/03. Đoàn thể",
    "{year}/04. Tài chính - Kế toán",
    "{year}/05. Tổ chức - Nhân sự",
    "{year}/06. Hành chính - Văn thư",
]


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
            # ghi tên cũ trước khi đổi, để hoàn tác đặt lại tên cũ
            undo_id = self._record_undo(
                "rename_folder", {"folder_id": fid, "old_name": f["name"]},
                f"Đổi tên thư mục “{f['name']}” thành “{new_name}”") if new_name != f["name"] else None
            parent_rel = f["rel_dir"].rsplit("/", 1)[0] if "/" in f["rel_dir"] else ""
            new_dir = folder_dirname(new_name, f["sort_order"])
            new_rel = f"{parent_rel}/{new_dir}" if parent_rel else new_dir
            old_rel = f["rel_dir"]
            if new_rel == old_rel:
                with self.tx():
                    self.db.execute("UPDATE folders SET name=? WHERE id=?", (new_name, fid))
                return
            if self.q1("SELECT id FROM folders WHERE rel_dir=?", (new_rel,)):
                self._prune_undo(undo_id, None)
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
                self._prune_undo(undo_id, None)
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
            self._drop_undo_refs(folder_ids=[fid])
            with self.tx():
                self.db.execute("DELETE FROM routing_rules WHERE folder_id=?", (fid,))
                self.db.execute("DELETE FROM folders WHERE id=?", (fid,))
                self.audit("FOLDER_DELETE", rel_dir=f["rel_dir"])
            try:
                os.rmdir(os.path.join(self.vault, *f["rel_dir"].split("/")))
            except OSError:
                pass

    # ------------------------------------------------ cây thư mục mẫu theo năm
    @staticmethod
    def _parse_template(lines):
        """Chuẩn hóa mẫu: bỏ dòng trống/dòng bắt đầu bằng #, bỏ dòng trùng (không phân biệt dấu).
        Dòng sai (rỗng một cấp, quá sâu, dấu {} lạ) báo lỗi rõ kèm số dòng."""
        if isinstance(lines, str):
            lines = lines.splitlines()
        out, seen = [], set()
        for i, raw in enumerate(lines or [], 1):
            line = str(raw or "").strip().replace("\\", "/").strip("/")
            if not line or line.startswith("#"):
                continue
            rest = line.replace("{year}", "")
            if "{" in rest or "}" in rest:
                raise QlvbError(f"Dòng {i} của mẫu có dấu ngoặc lạ: chỉ dùng {{year}} để thay năm")
            parts = [s.strip() for s in line.split("/")]
            if any(not s or s in (".", "..") for s in parts):
                raise QlvbError(f"Dòng {i} của mẫu không hợp lệ: “{raw}” (mỗi cấp thư mục phải có tên)")
            if len(parts) > MAX_DEPTH:
                raise QlvbError(f"Dòng {i} của mẫu sâu {len(parts)} cấp, tối đa {MAX_DEPTH} cấp thư mục")
            if any(len(s) > 100 for s in parts):
                raise QlvbError(f"Dòng {i} của mẫu có tên thư mục quá dài (tối đa 100 ký tự mỗi cấp)")
            norm_line = "/".join(norm(s) for s in parts)
            if norm_line in seen:
                continue
            seen.add(norm_line)
            out.append("/".join(parts))
        if not out:
            raise QlvbError("Mẫu cây thư mục đang trống: hãy nhập ít nhất một dòng, ví dụ {year}/01. Đảng ủy")
        if len(out) > 200:
            raise QlvbError("Mẫu cây thư mục quá nhiều dòng (tối đa 200 dòng)")
        return out

    def get_folder_template(self):
        with self.lock:
            row = self.q1("SELECT value FROM meta WHERE key='folder_template'")
        if row and row["value"]:
            try:
                return self._parse_template(json.loads(row["value"]))
            except (ValueError, QlvbError):
                pass  # mẫu đã lưu hỏng thì dùng mẫu mặc định, không chặn người dùng
        return list(DEFAULT_FOLDER_TEMPLATE)

    def set_folder_template(self, lines):
        lines = self._parse_template(lines)
        with self.lock, self.tx():
            self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('folder_template',?)",
                            (json.dumps(lines, ensure_ascii=False),))
            self.audit("FOLDER_TEMPLATE_SAVE", None, lines=len(lines))
        return lines

    def create_folder_tree(self, year=None):
        """Tạo cây thư mục theo mẫu đã lưu, thay {year} bằng năm. Chỉ tạo thư mục chưa có:
        cùng cấp đã có tên khớp (không phân biệt dấu/hoa thường) thì bỏ qua, chạy lại không trùng."""
        if year in (None, ""):
            year = datetime.date.today().year
        if not re.fullmatch(r"\d{4}", str(year).strip()) or not 1900 <= int(year) <= 2100:
            raise QlvbError(f"Năm “{year}” không hợp lệ (nhập 4 chữ số, ví dụ {datetime.date.today().year})")
        year = int(year)
        lines = self.get_folder_template()  # kiểm toàn bộ mẫu trước khi tạo bất kỳ thư mục nào
        created, skipped, counted = [], [], set()
        with self.lock:
            for line in lines:
                parent_id, path = None, []
                for name in line.replace("{year}", str(year)).split("/"):
                    path.append(name)
                    key = "/".join(norm(s) for s in path)
                    first = key not in counted  # thư mục cha chung của nhiều dòng chỉ đếm một lần
                    counted.add(key)
                    hit = next((r for r in self.q(
                        "SELECT id, name FROM folders WHERE coalesce(parent_id,0)=? AND is_pool=0",
                        (parent_id or 0,)) if norm(r["name"]).strip() == norm(name).strip()), None)
                    if hit:
                        parent_id = hit["id"]
                        if first:
                            skipped.append("/".join(path))
                    else:
                        parent_id = self.create_folder(name, parent_id)
                        if first:
                            created.append("/".join(path))
            with self.tx():
                self.audit("FOLDER_TREE_CREATE", None, year=year, created=len(created), skipped=len(skipped))
        return {"year": year, "created": len(created), "skipped": len(skipped),
                "created_paths": created, "skipped_paths": skipped}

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
