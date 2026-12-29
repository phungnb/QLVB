"""Vòng đời: hết hiệu lực, thùng rác, nhãn, quan hệ văn bản."""
import datetime
import os

from ..constants import RELATIONS, TRASH_DAYS, TRASH_DIR
from ..core.utils import now_iso
from ..core.vnnorm import norm
from ..errors import QlvbError


class LifecycleMixin:
    def expire_due(self, today=None):
        """Văn bản có ngày hết hiệu lực < hôm nay mà vẫn 'Còn hiệu lực' -> 'Hết hiệu lực'."""
        today = today or datetime.date.today().isoformat()
        with self.lock, self.tx():
            rows = self.q("""SELECT id FROM documents WHERE is_deleted=0 AND validity='CON_HIEU_LUC'
                             AND expiry_date!='' AND expiry_date IS NOT NULL AND expiry_date < ?""", (today,))
            for r in rows:
                self.db.execute("UPDATE documents SET validity='HET_HIEU_LUC', updated_at=? WHERE id=?", (now_iso(), r["id"]))
                self.audit("AUTO_EXPIRE", r["id"], today=today)
        return len(rows)

    def trash_docs(self, ids):
        with self.lock:
            # ghi danh sách trước khi đưa vào Thùng rác, để hoàn tác khôi phục đúng những văn bản này
            todo = [i for i in ids if not self.get_doc(i)["is_deleted"]]
            undo_id = self._record_undo("trash", {"ids": todo},
                                        f"Đưa {len(todo)} văn bản vào Thùng rác") if todo else None
            ok, errors, done = 0, [], []
            for i in ids:
                d = self.get_doc(i)
                if d["is_deleted"]:
                    continue
                files = self.q("SELECT * FROM files WHERE document_id=? AND rel_path IS NOT NULL", (i,))
                try:
                    self._relocate([(f, f"{TRASH_DIR}/{f['id']}_{os.path.basename(f['rel_path'])}") for f in files])
                except QlvbError as e:
                    errors.append(str(e)); continue
                with self.tx():
                    self.db.execute("UPDATE documents SET is_deleted=1, deleted_at=? WHERE id=?", (now_iso(), i))
                    self.audit("TRASH", i)
                ok += 1; done.append(i)
            self._prune_undo(undo_id, {"ids": done} if done else None,
                             f"Đưa {len(done)} văn bản vào Thùng rác")
            self._batch_result(ok, errors, "xóa")

    def restore_docs(self, ids):
        with self.lock:
            ok, errors = 0, []
            for i in ids:
                d = self.get_doc(i)
                if not d["is_deleted"]:
                    continue
                folder = self.folder(d["folder_id"])
                files = self.q("SELECT * FROM files WHERE document_id=? AND rel_path IS NOT NULL", (i,))
                try:
                    self._relocate([(f, self._target_name(d, folder["rel_dir"], f["ext"], f["version_no"],
                                                          exclude_file_id=f["id"])) for f in files])
                except QlvbError as e:
                    errors.append(str(e)); continue
                with self.tx():
                    self.db.execute("UPDATE documents SET is_deleted=0, deleted_at=NULL WHERE id=?", (i,))
                    self.audit("RESTORE", i)
                    self._reindex(i)
                ok += 1
            self._batch_result(ok, errors, "khôi phục")

    def purge_trash(self, older_than_days=TRASH_DAYS, ids=None):
        """Xóa vĩnh viễn. Mặc định chỉ văn bản đã ở thùng rác quá 30 ngày."""
        with self.lock:
            if ids:
                rows = self.q(f"SELECT id FROM documents WHERE is_deleted=1 AND id IN ({','.join('?' * len(ids))})", ids)
            else:
                cutoff = (datetime.datetime.now() - datetime.timedelta(days=older_than_days)).strftime("%Y-%m-%d %H:%M:%S")
                rows = self.q("SELECT id FROM documents WHERE is_deleted=1 AND deleted_at < ?", (cutoff,))
            self._drop_undo_refs(doc_ids=[r["id"] for r in rows])
            for r in rows:
                i = r["id"]
                files = self.q("SELECT * FROM files WHERE document_id=?", (i,))
                with self.tx():
                    for f in files:
                        self.db.execute("DELETE FROM file_text WHERE file_id=?", (f["id"],))
                    self.db.execute("DELETE FROM files WHERE document_id=?", (i,))
                    self.db.execute("DELETE FROM doc_tags WHERE document_id=?", (i,))
                    self.db.execute("DELETE FROM relations WHERE from_doc=? OR to_doc=?", (i, i))
                    self.db.execute("UPDATE documents SET current_file_id=NULL WHERE id=?", (i,))
                    self.db.execute("DELETE FROM documents WHERE id=?", (i,))
                    self.db.execute("DELETE FROM docs_fts WHERE rowid=?", (i,))
                    self.audit("PURGE", None, doc=i)
                for f in files:
                    if f["rel_path"]:
                        try:
                            os.remove(os.path.join(self.vault, *f["rel_path"].split("/")))
                        except OSError:
                            pass
            return len(rows)

    def set_tags(self, doc_ids, add=(), remove=()):
        with self.lock, self.tx():
            for name in add:
                name = " ".join(name.split()).lstrip("#").strip()[:50]
                if not name:
                    continue
                t = self._find_tag(name)
                if not t:
                    self.db.execute("INSERT INTO tags(name) VALUES(?)", (name,))
                    t = self._find_tag(name)
                tid = t["id"]
                for d in doc_ids:
                    self.db.execute("INSERT OR IGNORE INTO doc_tags(document_id,tag_id) VALUES(?,?)", (d, tid))
            for name in remove:
                t = self._find_tag(" ".join(name.split()).lstrip("#").strip())
                if t:
                    for d in doc_ids:
                        self.db.execute("DELETE FROM doc_tags WHERE document_id=? AND tag_id=?", (d, t["id"]))
            for d in doc_ids:
                self._reindex(d)
                self.audit("TAGS", d, add=list(add), remove=list(remove))

    def _find_tag(self, name):
        """Nhãn không phân biệt hoa thường và dấu: 'DuAnA' và 'duana' là một nhãn."""
        key = norm(name)
        for t in self.q("SELECT * FROM tags"):
            if norm(t["name"]) == key:
                return t
        return None

    def list_tags(self):
        with self.lock:
            return self.q("""SELECT t.*, count(d.id) AS n FROM tags t LEFT JOIN doc_tags dt ON dt.tag_id=t.id
                             LEFT JOIN documents d ON d.id=dt.document_id AND d.is_deleted=0
                             GROUP BY t.id ORDER BY t.name""")

    def add_relation(self, from_doc, to_doc, kind):
        if kind not in RELATIONS:
            raise QlvbError("Loại quan hệ không hợp lệ")
        if from_doc == to_doc:
            raise QlvbError("Văn bản không thể quan hệ với chính nó")
        with self.lock, self.tx():
            self.get_doc(from_doc); self.get_doc(to_doc)
            if kind in ("THAY_THE", "BAI_BO") and self.q1(
                    "SELECT id FROM relations WHERE from_doc=? AND to_doc=? AND kind IN ('THAY_THE','BAI_BO')",
                    (to_doc, from_doc)):
                raise QlvbError("Văn bản kia đang thay thế/bãi bỏ văn bản này. Có thể bạn chọn nhầm chiều.")
            self.db.execute("INSERT OR IGNORE INTO relations(from_doc,to_doc,kind) VALUES(?,?,?)", (from_doc, to_doc, kind))
            if kind in ("THAY_THE", "BAI_BO"):
                self.db.execute("UPDATE documents SET validity=?, updated_at=? WHERE id=?",
                                ("BI_THAY_THE" if kind == "THAY_THE" else "HET_HIEU_LUC", now_iso(), to_doc))
                self._reindex(to_doc)
            self.audit("RELATION_ADD", from_doc, kind=kind, to=to_doc)

    def delete_relation(self, rid):
        """Gỡ quan hệ. Gỡ 'thay thế/bãi bỏ' làm nhầm thì văn bản bị tác động trở lại 'Còn hiệu lực'
        (nếu không còn văn bản nào khác thay thế/bãi bỏ nó)."""
        with self.lock, self.tx():
            r = self.q1("SELECT * FROM relations WHERE id=?", (rid,))
            if not r:
                return
            self.db.execute("DELETE FROM relations WHERE id=?", (rid,))
            if r["kind"] in ("THAY_THE", "BAI_BO") and not self.q1(
                    "SELECT id FROM relations WHERE to_doc=? AND kind IN ('THAY_THE','BAI_BO')", (r["to_doc"],)):
                self.db.execute("""UPDATE documents SET validity='CON_HIEU_LUC', updated_at=?
                                   WHERE id=? AND validity IN ('BI_THAY_THE','HET_HIEU_LUC')""", (now_iso(), r["to_doc"]))
                self._reindex(r["to_doc"])
            self.audit("RELATION_DELETE", r["from_doc"], kind=r["kind"], to=r["to_doc"])
