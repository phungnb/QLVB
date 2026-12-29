"""Hoàn tác thao tác gần nhất: chuyển thư mục, sửa hàng loạt, đưa vào Thùng rác, đổi tên thư mục.

Trước khi làm, thao tác ngược (trạng thái cũ) được ghi vào undo_ops. Hoàn tác chạy đúng
thao tác ngược đó với cờ _undoing để không tự ghi thêm một mục hoàn tác mới; bấm hoàn tác
nhiều lần sẽ lùi dần qua các thao tác trước. Thao tác tự động (định tuyến khi nạp tệp)
không ghi mục hoàn tác, để nút Hoàn tác luôn đúng ý người dùng.
"""
import json

from ..errors import QlvbError


class UndoMixin:
    def _record_undo(self, kind, payload, description):
        """Ghi thao tác ngược trước khi thực hiện. Trả về id, hoặc None nếu đang hoàn tác /
        thao tác tự động (không ghi)."""
        if getattr(self, "_undoing", False) or getattr(self, "_no_undo", False):
            return None
        with self.tx():
            cur = self.db.execute(
                "INSERT INTO undo_ops(kind,payload_json,description) VALUES(?,?,?)",
                (kind, json.dumps(payload, ensure_ascii=False), description))
        return cur.lastrowid

    def _prune_undo(self, undo_id, payload, description=None):
        """Sau khi làm: chỉ giữ phần đã làm được. payload rỗng/None thì bỏ hẳn mục hoàn tác
        (thao tác hỏng toàn bộ thì không có gì để hoàn tác)."""
        if undo_id is None:
            return
        with self.tx():
            if payload:
                self.db.execute("UPDATE undo_ops SET payload_json=?, description=coalesce(?,description) WHERE id=?",
                                (json.dumps(payload, ensure_ascii=False), description, undo_id))
            else:
                self.db.execute("DELETE FROM undo_ops WHERE id=?", (undo_id,))

    def undo_info(self):
        """Mô tả thao tác gần nhất chưa hoàn tác, hoặc None nếu không còn gì."""
        with self.lock:
            r = self.q1("""SELECT kind, description, created_at FROM undo_ops
                           WHERE undone=0 ORDER BY id DESC LIMIT 1""")
        return r

    def undo_last(self):
        """Hoàn tác thao tác gần nhất. Lỗi (ví dụ tệp đang mở) thì báo rõ, dữ liệu giữ nguyên
        và mục hoàn tác vẫn còn để đóng tệp rồi bấm lại."""
        with self.lock:
            r = self.q1("SELECT * FROM undo_ops WHERE undone=0 ORDER BY id DESC LIMIT 1")
            if not r:
                raise QlvbError("Không có thao tác nào để hoàn tác")
            payload = json.loads(r["payload_json"])
            self._undoing = True
            try:
                self._apply_undo(r["kind"], payload)
            except QlvbError as e:
                raise QlvbError(f"Chưa hoàn tác được ({r['description']}): {e}") from e
            finally:
                self._undoing = False
            with self.tx():
                self.db.execute("UPDATE undo_ops SET undone=1 WHERE id=?", (r["id"],))
                self.audit("UNDO", None, kind=r["kind"], description=r["description"])
            return {"kind": r["kind"], "description": r["description"]}

    def _apply_undo(self, kind, payload):
        if kind == "move":
            by_folder = {}
            for item in payload["items"]:
                by_folder.setdefault(item["folder_id"], []).append(item["id"])
            errors = []
            for folder_id, ids in by_folder.items():
                try:
                    self.move_docs(ids, folder_id)
                except QlvbError as e:
                    errors.append(str(e))
            if errors:
                raise QlvbError(errors[0])
        elif kind == "update":
            errors = []
            for item in payload["items"]:
                try:
                    self.update_docs([item["id"]], item["fields"])
                except QlvbError as e:
                    errors.append(str(e))
            if errors:
                raise QlvbError(errors[0])
        elif kind == "trash":
            self.restore_docs(payload["ids"])
        elif kind == "rename_folder":
            self.rename_folder(payload["folder_id"], payload["old_name"])
        else:  # dữ liệu lạ (bản cũ hơn ghi): báo rõ thay vì im lặng bỏ qua
            raise QlvbError("Thao tác này không hoàn tác được")

    def _drop_undo_refs(self, doc_ids=(), folder_ids=()):
        """Xóa vĩnh viễn văn bản / xóa thư mục: gỡ các mục hoàn tác nhắc tới chúng,
        kẻo một mục không thể hoàn tác nữa chặn hết các thao tác trước đó."""
        docs, folders = set(doc_ids), set(folder_ids)
        if not docs and not folders:
            return
        with self.tx():
            for r in self.q("SELECT id, kind, payload_json FROM undo_ops WHERE undone=0"):
                payload = json.loads(r["payload_json"])
                if r["kind"] in ("move", "update"):
                    payload["items"] = [it for it in payload["items"]
                                        if it["id"] not in docs and it.get("folder_id") not in folders]
                    empty = not payload["items"]
                elif r["kind"] == "trash":
                    payload["ids"] = [i for i in payload["ids"] if i not in docs]
                    empty = not payload["ids"]
                elif r["kind"] == "rename_folder":
                    empty = payload["folder_id"] in folders
                else:
                    continue
                if empty:
                    self.db.execute("DELETE FROM undo_ops WHERE id=?", (r["id"],))
                else:
                    self.db.execute("UPDATE undo_ops SET payload_json=? WHERE id=?",
                                    (json.dumps(payload, ensure_ascii=False), r["id"]))
