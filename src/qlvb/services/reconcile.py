"""Đối soát kho với đĩa. Lượt nhanh chỉ stat (size + mtime); chỉ băm tệp thay đổi hoặc tệp lạ.
Kết quả ghi vào bảng reconcile_events để giao diện hiển thị và người dùng xử lý."""
import os

from ..constants import TRASH_DIR
from ..core.paths import is_junk
from ..core.utils import now_iso, sha256_file


def walk_vault(vault):
    for dp, dn, fn in os.walk(vault):
        dn[:] = [d for d in dn if not d.startswith(".")]
        for f in fn:
            if is_junk(f):
                continue
            full = os.path.join(dp, f)
            yield os.path.relpath(full, vault).replace(os.sep, "/"), full


def follow_explorer_moves(s, relinked):
    """Người dùng kéo tệp sang thư mục khác hoặc đổi tên thư mục ngay trong Explorer:
    - tệp nằm trong thư mục của một thư mục khác trong phần mềm -> văn bản chuyển theo;
    - cả thư mục bị đổi tên -> cập nhật đường dẫn thư mục trong phần mềm (giữ tên hiển thị)."""
    if not relinked:
        return
    with s.lock:
        folders = s.q("SELECT * FROM folders")
        by_dir = {f["rel_dir"]: f for f in folders}
        moved_dirs = {}
        def parent(rel):
            return rel.rsplit("/", 1)[0] if "/" in rel else ""
        for _k, _fid, new_rel, old_rel in relinked:
            old_dir, new_dir = parent(old_rel), parent(new_rel)
            if old_dir != new_dir:
                moved_dirs.setdefault(old_dir, set()).add(new_dir)
        with s.tx():
            for old_dir, new_dirs in moved_dirs.items():
                f = by_dir.get(old_dir)
                if not f or len(new_dirs) != 1:
                    continue
                new_dir = next(iter(new_dirs))
                if (new_dir and new_dir not in by_dir and not os.path.isdir(os.path.join(s.vault, *old_dir.split("/")))
                        and not f["is_pool"]):
                    s.db.execute("UPDATE folders SET rel_dir=? WHERE id=?", (new_dir, f["id"]))
                    for c in s.q("SELECT id, rel_dir FROM folders WHERE rel_dir LIKE ?", (old_dir + "/%",)):
                        s.db.execute("UPDATE folders SET rel_dir=? WHERE id=?", (new_dir + c["rel_dir"][len(old_dir):], c["id"]))
                    by_dir[new_dir] = f
                    s.audit("FOLDER_RENAMED_EXT", old=old_dir, new=new_dir)
            for _k, fid, new_rel, _old in relinked:
                new_dir = new_rel.rsplit("/", 1)[0] if "/" in new_rel else ""
                target = by_dir.get(new_dir)
                row = s.q1("SELECT d.id, d.folder_id, d.current_file_id AS cur FROM files f JOIN documents d ON d.id=f.document_id "
                           "WHERE f.id=?", (fid,))
                if target and row and row["cur"] == fid and target["id"] != row["folder_id"]:
                    s.db.execute("UPDATE documents SET folder_id=?, updated_at=? WHERE id=? AND current_file_id=?",
                                 (target["id"], now_iso(), row["id"], fid))
                    s.audit("MOVED_EXT", row["id"], folder=target["name"])


def run(store):
    s = store
    with s.lock:
        known = {r["rel_path"]: r for r in s.q(
            "SELECT id, document_id, rel_path, size, mtime_ns, sha256, state FROM files WHERE rel_path IS NOT NULL "
            "AND rel_path NOT LIKE ?", (TRASH_DIR + "/%",))}
        externals = s.q("SELECT id, document_id, ext_path, size, mtime_ns, sha256, state FROM files WHERE ext_path IS NOT NULL")
    seen, unknown, events, hashed = set(), [], [], 0
    for rel, full in walk_vault(s.vault):
        try:
            st = os.stat(full)
        except OSError:
            continue
        rec = known.get(rel)
        if rec:
            seen.add(rel)
            if rec["size"] == st.st_size and rec["mtime_ns"] == st.st_mtime_ns:
                if rec["state"] == "MISSING":  # tệp được trả lại chỗ cũ (Recycle Bin, chép lại từ bản lưu)
                    with s.lock, s.tx():
                        s.db.execute("UPDATE files SET state='OK' WHERE id=?", (rec["id"],))
                        s.audit("FILE_BACK", rec["document_id"], path=rel)
                continue
            h = sha256_file(full); hashed += 1
            with s.lock, s.tx():
                if h != rec["sha256"]:
                    from .extract import extract
                    text, needs_ocr, _ = extract(full)
                    s.db.execute("UPDATE files SET size=?, mtime_ns=?, sha256=?, state='MODIFIED_EXT', ocr_status=? WHERE id=?",
                                 (st.st_size, st.st_mtime_ns, h, "PENDING" if needs_ocr else "NONE", rec["id"]))
                    s._store_text(rec["id"], text)
                    s._reindex(rec["document_id"])
                    s.audit("MODIFIED_EXTERNALLY", rec["document_id"], path=rel)
                    events.append(("MODIFIED", rec["id"], rel, None))
                else:
                    s.db.execute("UPDATE files SET size=?, mtime_ns=?, state=CASE WHEN state='MISSING' THEN 'OK' ELSE state END "
                                 "WHERE id=?", (st.st_size, st.st_mtime_ns, rec["id"]))
        else:
            unknown.append((rel, full, st))
    missing = {rel: r for rel, r in known.items() if rel not in seen}
    by_sha = {}
    for r in missing.values():
        by_sha.setdefault(r["sha256"], []).append(r)
    with s.lock:
        present = {r["sha256"] for r in s.q("SELECT sha256 FROM files WHERE state!='MISSING'")} - set(by_sha)
    hashed_unknown = []
    for rel, full, st in unknown:
        try:
            hashed_unknown.append((rel, full, st, sha256_file(full))); hashed += 1
        except OSError:
            pass
    rest = []
    for rel, full, st, h in hashed_unknown:
        cands = by_sha.get(h)
        if cands:
            cands.sort(key=lambda c: os.path.basename(c["rel_path"]) != os.path.basename(rel))
            r = cands.pop(0)
            if not cands:
                del by_sha[h]
            missing.pop(r["rel_path"], None)
            present.add(h)
            with s.lock, s.tx():
                s.db.execute("UPDATE files SET rel_path=?, size=?, mtime_ns=?, state='OK' WHERE id=?",
                             (rel, st.st_size, st.st_mtime_ns, r["id"]))
                s.audit("RELINKED", r["document_id"], old=r["rel_path"], new=rel)
            events.append(("RELINKED", r["id"], rel, r["rel_path"]))
        else:
            rest.append((rel, full, st, h))
    follow_explorer_moves(s, [e for e in events if e[0] == "RELINKED"])
    for rel, _full, _st, h in rest:
        if h in present:
            events.append(("DUPLICATE", None, rel, None)); continue
        stem = os.path.splitext(os.path.basename(rel))[0].lower()
        ext = os.path.splitext(rel)[1].lower()
        sug = [m for m in missing.values() if os.path.splitext(m["rel_path"])[1].lower() == ext and
               (os.path.dirname(m["rel_path"]) == os.path.dirname(rel) or
                os.path.splitext(os.path.basename(m["rel_path"]))[0].lower()[:12] == stem[:12])]
        if sug:
            events.append(("SUGGEST_LINK", sug[0]["id"], rel, sug[0]["rel_path"]))
        else:
            events.append(("NEW", None, rel, None))
    with s.lock, s.tx():
        for rel, r in missing.items():
            s.db.execute("UPDATE files SET state='MISSING' WHERE id=?", (r["id"],))
            if not any(e[0] == "SUGGEST_LINK" and e[1] == r["id"] for e in events):
                events.append(("MISSING", r["id"], rel, None))
        # tệp chỉ lập chỉ mục tại chỗ
        for f in externals:
            try:
                st = os.stat(f["ext_path"])
            except OSError:
                if f["state"] != "MISSING":
                    s.db.execute("UPDATE files SET state='MISSING' WHERE id=?", (f["id"],))
                events.append(("MISSING", f["id"], f["ext_path"], None)); continue
            if f["state"] == "MISSING":
                s.db.execute("UPDATE files SET state='OK' WHERE id=?", (f["id"],))
            if st.st_size != f["size"] or st.st_mtime_ns != f["mtime_ns"]:
                s.db.execute("UPDATE files SET size=?, mtime_ns=?, state='MODIFIED_EXT' WHERE id=?",
                             (st.st_size, st.st_mtime_ns, f["id"]))
        s.db.execute("DELETE FROM reconcile_events")
        for kind, fid, rel, other in events:
            if kind in ("SUGGEST_LINK", "MISSING", "DUPLICATE", "NEW"):
                s.db.execute("INSERT INTO reconcile_events(kind,file_id,rel_path,other_path) VALUES(?,?,?,?)",
                             (kind, fid, rel, other))
        s.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('last_reconcile',?)", (now_iso(),))
    summary = {}
    for e in events:
        summary[e[0]] = summary.get(e[0], 0) + 1
    return {"summary": summary, "hashed": hashed}


def list_events(store):
    with store.lock:
        return store.q("""SELECT e.*, d.stt, d.doc_number, d.summary, f.document_id FROM reconcile_events e
                          LEFT JOIN files f ON f.id=e.file_id LEFT JOIN documents d ON d.id=f.document_id
                          ORDER BY e.kind, e.id""")


def resolve(store, event_id, action):
    """action: LINK (nối tệp mới vào bản ghi), NEW_DOC (nạp tệp lạ thành văn bản mới), TRASH_DOC (đưa văn bản mất tệp
    vào thùng rác), DELETE_FILE (xóa bản sao trùng trên đĩa), IGNORE."""
    s = store
    with s.lock:
        e = s.q1("SELECT * FROM reconcile_events WHERE id=?", (event_id,))
        if not e:
            raise ValueError("Không còn sự kiện này")
        full = os.path.join(s.vault, *e["rel_path"].split("/")) if e["kind"] in ("SUGGEST_LINK", "NEW", "DUPLICATE") else None
        if full and action != "IGNORE" and not os.path.isfile(full):
            with s.tx():
                s.db.execute("DELETE FROM reconcile_events WHERE id=?", (event_id,))
            raise ValueError("Tệp này không còn trên đĩa (đã bị xóa hoặc đổi chỗ). Hãy chạy đối soát lại.")
        if action == "LINK" and e["kind"] == "SUGGEST_LINK":
            st = os.stat(full)
            from .extract import extract
            text, needs_ocr, _ = extract(full)
            with s.tx():
                f = s.q1("SELECT * FROM files WHERE id=?", (e["file_id"],))
                s.db.execute("UPDATE files SET rel_path=?, size=?, mtime_ns=?, sha256=?, state='MODIFIED_EXT', ocr_status=? WHERE id=?",
                             (e["rel_path"], st.st_size, st.st_mtime_ns, sha256_file(full), "PENDING" if needs_ocr else "NONE", f["id"]))
                s._store_text(f["id"], text)
                s._reindex(f["document_id"])
                s.audit("RELINK_MANUAL", f["document_id"], new=e["rel_path"])
        elif action == "NEW_DOC" and e["kind"] in ("SUGGEST_LINK", "NEW"):
            # chuyển tệp ra ngoài cây thư mục rồi nạp như tệp mới vào Bể chứa
            tmp = os.path.join(s.data, "incoming_" + os.path.basename(full))
            os.replace(full, tmp)
            r = s.import_file(tmp, mode="MOVE", skip_dup=False)
            if r["status"] != "ADDED":
                if os.path.exists(tmp):
                    os.replace(tmp, full)  # trả tệp về chỗ cũ, không để thất lạc trong thư mục data
                raise ValueError(r.get("message") or "Không nạp được tệp này")
            if e["kind"] == "SUGGEST_LINK":
                with s.tx():
                    s.db.execute("INSERT INTO reconcile_events(kind,file_id,rel_path) VALUES('MISSING',?,?)",
                                 (e["file_id"], e["other_path"]))
        elif action == "TRASH_DOC" and e["kind"] == "MISSING" and e["file_id"]:
            f = s.q1("SELECT document_id FROM files WHERE id=?", (e["file_id"],))
            s.trash_docs([f["document_id"]])
        elif action == "DELETE_FILE" and e["kind"] == "DUPLICATE":
            os.remove(full)
        elif action != "IGNORE":
            raise ValueError("Thao tác không phù hợp với sự kiện")
        with s.tx():
            s.db.execute("DELETE FROM reconcile_events WHERE id=?", (event_id,))


def relink_missing(store, file_id, new_path):
    """Trỏ lại tệp bị mất tới một tệp người dùng chọn: chép tệp đó về đúng vị trí trong kho."""
    import shutil
    s = store
    with s.lock:
        f = s.q1("SELECT * FROM files WHERE id=?", (file_id,))
        if not f or not f["rel_path"]:
            raise ValueError("Không tìm thấy tệp")
        if not os.path.isfile(new_path):
            raise ValueError("Tệp đã chọn không tồn tại")
        dst = os.path.join(s.vault, *f["rel_path"].split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(new_path, dst)
        st = os.stat(dst)
        h = sha256_file(dst)
        with s.tx():
            s.db.execute("UPDATE files SET size=?, mtime_ns=?, state=?, sha256=? WHERE id=?",
                         (st.st_size, st.st_mtime_ns, "OK" if h == f["sha256"] else "MODIFIED_EXT", h, file_id))
            s.db.execute("DELETE FROM reconcile_events WHERE file_id=? AND kind='MISSING'", (file_id,))
            s.audit("RELINK_PICK", f["document_id"], src=new_path)
