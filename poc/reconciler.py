"""PoC 3: Vault Reconciler + nhật ký pending_ops.
- Lượt nhanh: chỉ stat (size + mtime_ns); chỉ băm SHA-256 tệp mới hoặc tệp đổi size/mtime.
- Phân loại: OK, MODIFIED (sửa tại chỗ, ví dụ lưu bằng Office), RELINKED (đổi tên/di chuyển, khớp SHA),
  SUGGEST_LINK (đổi tên + sửa: không khớp SHA, gợi ý theo tên/đuôi), DUPLICATE (bản sao trùng SHA),
  NEW (tệp lạ xuất hiện trong kho), MISSING_FILE.
- Di chuyển tệp có nhật ký: ghi pending_op -> os.replace -> cập nhật DB + xóa pending_op trong 1 giao dịch.
  recover() hoàn tất hoặc hủy các thao tác dở dang sau khi tiến trình bị kill."""
import hashlib, os, sqlite3, sys

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, rel_path TEXT UNIQUE, size INT, mtime_ns INT,
    sha256 TEXT, state TEXT DEFAULT 'OK');
CREATE INDEX IF NOT EXISTS ix_sha ON files(sha256);
CREATE TABLE IF NOT EXISTS pending_ops(id INTEGER PRIMARY KEY, op TEXT, file_id INT, src TEXT, dst TEXT);
"""
SKIP_PREFIX = ("~$", ".~lock")
SKIP_EXT = (".tmp",)

def sha256(path, buf=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(buf)
            if not b: break
            h.update(b)
    return h.hexdigest()

def open_db(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.executescript(SCHEMA)
    return db

def walk(root):
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if not d.startswith(".")]
        for f in fn:
            if f.startswith(SKIP_PREFIX) or f.lower().endswith(SKIP_EXT) or f == "Thumbs.db":
                continue
            full = os.path.join(dp, f)
            yield os.path.relpath(full, root).replace(os.sep, "/"), full

def add_file(db, root, rel):
    full = os.path.join(root, rel)
    st = os.stat(full)
    db.execute("INSERT INTO files(rel_path,size,mtime_ns,sha256) VALUES(?,?,?,?)",
               (rel, st.st_size, st.st_mtime_ns, sha256(full)))

def reconcile(db, root):
    """Trả về dict thống kê + danh sách sự kiện. Không tự xóa bản ghi nào."""
    known = {r[1]: r for r in db.execute("SELECT id,rel_path,size,mtime_ns,sha256 FROM files")}
    seen = set(); events = []; hashed = 0; unknown = []
    db.execute("BEGIN")
    for rel, full in walk(root):
        st = os.stat(full)
        rec = known.get(rel)
        if rec:
            seen.add(rel)
            if rec[2] == st.st_size and rec[3] == st.st_mtime_ns:
                continue  # lượt nhanh: không băm
            h = sha256(full); hashed += 1
            if h != rec[4]:
                events.append(("MODIFIED", rel))
            db.execute("UPDATE files SET size=?,mtime_ns=?,sha256=?,state='OK' WHERE id=?",
                       (st.st_size, st.st_mtime_ns, h, rec[0]))
        else:
            unknown.append((rel, full, st))
    missing = {rel: r for rel, r in known.items() if rel not in seen}
    by_sha = {}
    for rel, r in missing.items():
        by_sha.setdefault(r[4], []).append(r)
    present_sha = {r[4] for rel, r in known.items() if rel in seen}
    hashed_unknown = []
    for rel, full, st in unknown:
        hashed_unknown.append((rel, full, st, sha256(full))); hashed += 1
    # lượt 1: nối lại khớp SHA, ưu tiên ứng viên trùng tên tệp
    rest = []
    for rel, full, st, h in sorted(hashed_unknown, key=lambda x: not any(
            os.path.basename(c[1]) == os.path.basename(x[0]) for c in by_sha.get(x[3], []))):
        cands = by_sha.get(h)
        if cands:
            cands.sort(key=lambda c: os.path.basename(c[1]) != os.path.basename(rel))
            r = cands.pop(0)
            if not cands: del by_sha[h]
            missing.pop(r[1], None); present_sha.add(h)
            db.execute("UPDATE files SET rel_path=?,size=?,mtime_ns=?,state='OK' WHERE id=?",
                       (rel, st.st_size, st.st_mtime_ns, r[0]))
            events.append(("RELINKED", r[1] + " -> " + rel))
        else:
            rest.append((rel, full, st, h))
    # lượt 2: trùng lặp / gợi ý / mới
    for rel, full, st, h in rest:
        if h in present_sha:
            events.append(("DUPLICATE", rel))
        else:
            # đổi tên + sửa: gợi ý theo đuôi tệp và thư mục/tên gần giống, KHÔNG tự nối
            stem = os.path.splitext(os.path.basename(rel))[0].lower()
            ext = os.path.splitext(rel)[1].lower()
            sug = [m for m in missing.values()
                   if os.path.splitext(m[1])[1].lower() == ext and
                   (os.path.dirname(m[1]) == os.path.dirname(rel) or
                    os.path.splitext(os.path.basename(m[1]))[0].lower()[:12] == stem[:12])]
            if sug:
                events.append(("SUGGEST_LINK", sug[0][1] + " ~> " + rel))
            else:
                events.append(("NEW", rel))
    for rel, r in missing.items():
        db.execute("UPDATE files SET state='MISSING_FILE' WHERE id=?", (r[0],))
        events.append(("MISSING_FILE", rel))
    db.execute("COMMIT")
    return {"hashed": hashed, "events": events}

# ---- di chuyển có nhật ký ----
CRASH_AT = os.environ.get("QLVB_CRASH_AT")  # 'after_log' | 'after_move' | None

def move(db, root, file_id, dst_rel):
    src_rel = db.execute("SELECT rel_path FROM files WHERE id=?", (file_id,)).fetchone()[0]
    db.execute("INSERT INTO pending_ops(op,file_id,src,dst) VALUES('MOVE',?,?,?)", (file_id, src_rel, dst_rel))
    if CRASH_AT == "after_log": os._exit(9)
    dst_full = os.path.join(root, dst_rel)
    os.makedirs(os.path.dirname(dst_full), exist_ok=True)
    os.replace(os.path.join(root, src_rel), dst_full)
    if CRASH_AT == "after_move": os._exit(9)
    db.execute("BEGIN")
    db.execute("UPDATE files SET rel_path=? WHERE id=?", (dst_rel, file_id))
    db.execute("DELETE FROM pending_ops WHERE file_id=? AND op='MOVE'", (file_id,))
    db.execute("COMMIT")

def recover(db, root):
    done = []
    for pid, op, fid, src, dst in db.execute("SELECT id,op,file_id,src,dst FROM pending_ops").fetchall():
        s = os.path.exists(os.path.join(root, src)); d = os.path.exists(os.path.join(root, dst))
        db.execute("BEGIN")
        if d and not s:
            db.execute("UPDATE files SET rel_path=? WHERE id=?", (dst, fid)); done.append(("ROLL_FORWARD", src, dst))
        elif s and not d:
            done.append(("ROLL_BACK", src, dst))
        else:
            done.append(("CONFLICT", src, dst))  # để Reconciler/ người dùng xử lý
        db.execute("DELETE FROM pending_ops WHERE id=?", (pid,))
        db.execute("COMMIT")
    return done

if __name__ == "__main__" and len(sys.argv) >= 2 and sys.argv[1] == "move":
    # dùng cho bài kill: python reconciler.py move DB ROOT FILE_ID DST
    _db = open_db(sys.argv[2]); move(_db, sys.argv[3], int(sys.argv[4]), sys.argv[5])
