"""Lược đồ SQLite và kết nối. Một tệp data/vault.db, WAL, foreign_keys bật."""
import sqlite3
import threading

from .vnnorm import norm

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS folders(
    id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES folders(id),
    name TEXT NOT NULL, rel_dir TEXT NOT NULL UNIQUE, is_pool INTEGER NOT NULL DEFAULT 0,
    sort_order INTEGER NOT NULL DEFAULT 0, created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS stt_counters(year INTEGER PRIMARY KEY, last_no INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS documents(
    id INTEGER PRIMARY KEY, folder_id INTEGER NOT NULL REFERENCES folders(id),
    stt TEXT NOT NULL UNIQUE,                 -- bất biến, dạng 2026-0001
    doc_number TEXT DEFAULT '',               -- số, ký hiệu
    doc_type TEXT DEFAULT '',                 -- loại văn bản (Quyết định, Hợp đồng...)
    flow TEXT DEFAULT 'NOI_BO',               -- DEN | DI | NOI_BO
    doc_date TEXT DEFAULT '',                 -- YYYY-MM-DD
    summary TEXT DEFAULT '',                  -- trích yếu
    issuer TEXT DEFAULT '',                   -- nơi gửi / nơi nhận / đối tác
    signer TEXT DEFAULT '',
    received_no TEXT DEFAULT '', received_date TEXT DEFAULT '',
    validity TEXT DEFAULT 'CON_HIEU_LUC',     -- CON_HIEU_LUC | HET_HIEU_LUC | BI_THAY_THE | NHAP
    notes TEXT DEFAULT '',
    current_file_id INTEGER,
    is_deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')),
    updated_at TEXT DEFAULT (datetime('now','localtime')));
CREATE INDEX IF NOT EXISTS ix_doc_folder ON documents(folder_id, is_deleted);
CREATE INDEX IF NOT EXISTS ix_doc_date ON documents(doc_date);
CREATE TABLE IF NOT EXISTS files(
    id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id),
    version_no INTEGER NOT NULL DEFAULT 1,
    rel_path TEXT,                            -- tương đối với vault/ (NULL nếu tệp ngoài kho)
    ext_path TEXT,                            -- đường dẫn tuyệt đối khi chỉ lập chỉ mục tại chỗ
    orig_name TEXT, ext TEXT, size INTEGER, mtime_ns INTEGER, sha256 TEXT,
    state TEXT NOT NULL DEFAULT 'OK',         -- OK | MODIFIED_EXT | MISSING
    ocr_status TEXT NOT NULL DEFAULT 'NONE',  -- NONE | PENDING | RUNNING | DONE | FAILED | NO_ENGINE
    ocr_progress TEXT DEFAULT '', text_chars INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE UNIQUE INDEX IF NOT EXISTS ux_files_rel ON files(rel_path) WHERE rel_path IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_files_sha ON files(sha256);
CREATE INDEX IF NOT EXISTS ix_files_doc ON files(document_id);
CREATE TABLE IF NOT EXISTS file_text(file_id INTEGER PRIMARY KEY REFERENCES files(id), body_z BLOB);
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(meta, body, content='', contentless_delete=1,
    tokenize="unicode61 remove_diacritics 0 tokenchars '/-.'");
CREATE TABLE IF NOT EXISTS relations(
    id INTEGER PRIMARY KEY, from_doc INTEGER NOT NULL REFERENCES documents(id),
    to_doc INTEGER NOT NULL REFERENCES documents(id),
    kind TEXT NOT NULL,                       -- THAY_THE | SUA_DOI | BO_SUNG | BAI_BO | LIEN_QUAN
    UNIQUE(from_doc, to_doc, kind));
CREATE TABLE IF NOT EXISTS tags(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, color TEXT DEFAULT '#ECECE7');
CREATE TABLE IF NOT EXISTS doc_tags(document_id INTEGER REFERENCES documents(id), tag_id INTEGER REFERENCES tags(id),
    PRIMARY KEY(document_id, tag_id));
CREATE TABLE IF NOT EXISTS routing_rules(
    id INTEGER PRIMARY KEY, folder_id INTEGER NOT NULL REFERENCES folders(id),
    kind TEXT NOT NULL,                       -- NUMBER_CONTAINS | KEYWORD
    pattern TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 100);
CREATE TABLE IF NOT EXISTS pending_ops(id INTEGER PRIMARY KEY, op TEXT, file_id INTEGER, src TEXT, dst TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS reconcile_events(
    id INTEGER PRIMARY KEY, kind TEXT, file_id INTEGER, rel_path TEXT, other_path TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS scan_jobs(
    id INTEGER PRIMARY KEY, target_path TEXT, mode TEXT, plan_json TEXT, status TEXT DEFAULT 'PLANNED',
    found INTEGER DEFAULT 0, added INTEGER DEFAULT 0, dup_skip INTEGER DEFAULT 0, junk_skip INTEGER DEFAULT 0,
    created_at TEXT DEFAULT (datetime('now','localtime')), finished_at TEXT);
CREATE TABLE IF NOT EXISTS audit_logs(
    id INTEGER PRIMARY KEY, document_id INTEGER, action TEXT NOT NULL, detail TEXT,
    created_at TEXT DEFAULT (datetime('now','localtime')));
"""

_local = threading.local()

def connect(path):
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=30000")
    db.create_function("vn", 1, lambda v: norm(v) if isinstance(v, str) else "", deterministic=True)
    return db

MIGRATIONS = {
    2: ["ALTER TABLE documents ADD COLUMN effective_date TEXT DEFAULT ''",
        "ALTER TABLE documents ADD COLUMN expiry_date TEXT DEFAULT ''",
        "CREATE INDEX IF NOT EXISTS ix_doc_expiry ON documents(expiry_date)"],
    # Sổ đến/đi: số đi + bộ đếm riêng theo chiều và năm (chỉ tăng, không cấp lại số đã dùng).
    3: ["ALTER TABLE documents ADD COLUMN sent_no TEXT DEFAULT ''",
        """CREATE TABLE IF NOT EXISTS register_counters(
               flow TEXT NOT NULL, year INTEGER NOT NULL, last_no INTEGER NOT NULL,
               PRIMARY KEY(flow, year))"""],
    # Nhãn độ mật cho văn bản và thư mục.
    4: ["ALTER TABLE documents ADD COLUMN secrecy TEXT DEFAULT ''",
        "ALTER TABLE folders ADD COLUMN secrecy TEXT DEFAULT ''"],
    # Hoàn tác thao tác gần nhất (payload_json = trạng thái cũ để quay lại).
    5: ["""CREATE TABLE IF NOT EXISTS undo_ops(
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload_json TEXT NOT NULL,
            description TEXT NOT NULL, created_at TEXT DEFAULT (datetime('now','localtime')),
            undone INTEGER NOT NULL DEFAULT 0)""",
        "CREATE INDEX IF NOT EXISTS ix_undo_pending ON undo_ops(undone, id)"],
    # Hạn xử lý, trạng thái xử lý, người xử lý.
    6: ["ALTER TABLE documents ADD COLUMN due_date TEXT DEFAULT ''",
        "ALTER TABLE documents ADD COLUMN task_status TEXT DEFAULT 'CHUA_XU_LY'",
        "ALTER TABLE documents ADD COLUMN assignee TEXT DEFAULT ''",
        "CREATE INDEX IF NOT EXISTS ix_doc_due ON documents(due_date, task_status)"],
}

def init(db):
    db.executescript(SCHEMA)
    db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES('schema_version','1')")
    cur = int(db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0])
    for v in sorted(MIGRATIONS):
        if v > cur:
            db.execute("BEGIN IMMEDIATE")
            for sql in MIGRATIONS[v]:
                m = sql.split("ADD COLUMN ")
                if len(m) == 2:
                    table = m[0].split()[-1]
                    cols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
                    if m[1].split()[0] in cols:
                        continue
                db.execute(sql)
            db.execute("UPDATE meta SET value=? WHERE key='schema_version'", (str(v),))
            db.execute("COMMIT")

class Tx:
    """with Tx(db): ... — BEGIN IMMEDIATE / COMMIT / ROLLBACK, lồng nhau an toàn."""
    def __init__(self, db): self.db = db; self.outer = False
    def __enter__(self):
        if not self.db.in_transaction:
            self.db.execute("BEGIN IMMEDIATE"); self.outer = True
        return self.db
    def __exit__(self, et, ev, tb):
        if self.outer:
            self.db.execute("ROLLBACK" if et else "COMMIT")
        return False
