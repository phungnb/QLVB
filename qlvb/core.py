"""Lõi QLVB MVP: kho văn bản, gợi ý đổi tên/phân loại, sổ đi/đến, hạn xử lý,
tìm không dấu (FTS5), cây thư mục chuẩn, sao lưu 1 bấm. Chỉ dùng thư viện chuẩn."""
import hashlib, io, json, re, sqlite3, unicodedata, zipfile
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from .vnnorm import fold, nfc, norm

LOAI = ["Quyết định", "Thông báo", "Báo cáo", "Kế hoạch", "Công văn",
        "Tờ trình", "Biên bản", "Hướng dẫn", "Chỉ thị", "Nghị quyết"]
TREE = ["00. Văn bản mới", "01. Đảng ủy", "02. Chính quyền", "03. Tuyên huấn",
        "04. Bảo vệ an ninh", "05. Dân vận", "06. Chính sách",
        "07. Kiểm tra, giám sát", "08. Quần chúng"]
NGANH = [  # (tên ngành, từ khóa nhận diện)
    ("01. Đảng ủy", ["đảng ủy", "chi bộ", "đảng viên", "sinh hoạt đảng"]),
    ("03. Tuyên huấn", ["tuyên huấn", "tuyên truyền", "giáo dục chính trị"]),
    ("04. Bảo vệ an ninh", ["bảo vệ an ninh", "an ninh", "bảo mật"]),
    ("05. Dân vận", ["dân vận", "quần chúng nhân dân", "kết nghĩa"]),
    ("06. Chính sách", ["chính sách", "thương binh", "liệt sĩ", "hậu phương"]),
    ("07. Kiểm tra, giám sát", ["kiểm tra", "giám sát", "kỷ luật"]),
    ("08. Quần chúng", ["đoàn thanh niên", "hội phụ nữ", "công đoàn", "quần chúng"]),
    ("02. Chính quyền", ["ủy ban nhân dân", "chính quyền", "hành chính"]),
]
CAP = [  # cấp gửi, xét từ cao xuống thấp
    ("Cấp trên", ["bộ quốc phòng", "tổng cục", "quân khu", "tỉnh ủy", "ủy ban nhân dân tỉnh"]),
    ("Cấp huyện", ["huyện ủy", "ủy ban nhân dân huyện", "ban chỉ huy quân sự huyện"]),
    ("Cấp xã", ["xã ủy", "ủy ban nhân dân xã", "ban chỉ huy quân sự xã", "chi bộ"]),
]
DATE_RE = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})")
SO_RE = re.compile(r"\b(\d{1,5}\s*/\s*[A-ZĐ][A-ZĐ0-9\-]{1,15})\b")
HAN_RE = re.compile(
    r"(?:trước ngày|chậm nhất(?: là)? ngày|hạn(?: xử lý)?(?: là| đến)?(?: ngày)?|"
    r"hoàn thành trước ngày|gửi về trước ngày)\s*(\d{1,2})[/-](\d{1,2})[/-](\d{4})",
    re.IGNORECASE)


def _d(m):
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except (ValueError, AttributeError):
        return None


def extract_text(name: str, data: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext in (".txt", ".md", ".csv", ".log"):
        return data.decode("utf-8", "replace")
    if ext in (".docx", ".xlsx", ".pptx"):
        out = []
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for part in sorted(z.namelist()):
                    if part.endswith(".xml") and any(
                            k in part for k in ("document", "sharedStrings", "slides/slide")):
                        root = ET.fromstring(z.read(part))
                        out.append(" ".join(t.text for t in root.iter()
                                            if t.text and t.text.strip()))
        except Exception:
            return ""
        return nfc("\n".join(out))
    if ext == ".pdf":
        try:
            import fitz  # PyMuPDF nếu có
            with fitz.open(stream=data, filetype="pdf") as doc:
                return nfc("\n".join(p.get_text() for p in doc))
        except Exception:
            txt = re.findall(rb"\(([^()]{2,})\)\s*Tj", data)
            return nfc(" ".join(t.decode("latin-1", "replace") for t in txt))
    return ""


def suggest(name: str, text: str) -> dict:
    """Gợi ý loại/số/ngày/trích yếu/hạn từ nội dung; người dùng duyệt trước khi lưu."""
    head = nfc(text[:4000])
    folded = fold(head)
    loai = next((l for l in LOAI if fold(l) in folded), "Văn bản")
    so = SO_RE.search(head.upper())
    ngay = DATE_RE.search(head)
    han_m = HAN_RE.search(head)
    trich = ""
    m = re.search(r"(?:V/v|Về việc)\s*[:\-]?\s*(.+)", head)
    if m:
        trich = m.group(1).strip()[:120]
    else:
        for line in head.splitlines():
            line = line.strip()
            if len(line) >= 15 and fold(loai) not in fold(line):
                trich = line[:120]
                break
    if not trich:
        trich = Path(name).stem.replace("_", " ").replace("-", " ").strip()
    ngay_iso = _d(ngay) if ngay else None
    ext = Path(name).suffix.lower() or ".txt"
    parts = [loai]
    if so:
        parts.append(so.group(1).replace(" ", "").replace("/", "-"))
    parts.append(trich)
    if ngay_iso:
        parts.append(ngay_iso)
    ten = re.sub(r'[\\/:*?"<>|]+', " ", " - ".join(parts))
    ten = re.sub(r"\s+", " ", ten).strip()[:150] + ext
    nganh, ly_do = TREE[0], "chưa thấy từ khóa ngành, để Văn bản mới"
    for ten_nganh, keys in NGANH:
        hit = next((k for k in keys if fold(k) in folded), None)
        if hit:
            nganh, ly_do = ten_nganh, f"thấy \u201c{hit}\u201d"
            break
    cap = next((c for c, keys in CAP if any(fold(k) in folded for k in keys)),
               "Cùng cấp")
    folder = f"{nganh}/{cap}/{loai}"
    return {"loai": loai, "so_hieu": so.group(1).replace(" ", "") if so else "",
            "ngay": ngay_iso or "", "trich_yeu": trich,
            "han": _d(han_m) if han_m else "", "ten_goi_y": ten,
            "thu_muc": folder, "nganh": nganh, "cap": cap, "ly_do": ly_do}


class Vault:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "qlvb.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS docs(
          id INTEGER PRIMARY KEY, ten TEXT, duong_dan TEXT, loai TEXT, so_hieu TEXT,
          ngay TEXT, trich_yeu TEXT, han TEXT, sha256 TEXT UNIQUE, noi_dung TEXT,
          xong INTEGER DEFAULT 0, tao_luc TEXT);
        CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(ten, noi_dung);
        CREATE TABLE IF NOT EXISTS so(
          id INTEGER PRIMARY KEY, chieu TEXT CHECK(chieu IN ('den','di')),
          so INTEGER, ngay TEXT, so_hieu TEXT, trich_yeu TEXT, doi_tac TEXT,
          han TEXT, trang_thai TEXT DEFAULT 'Đang xử lý', doc_id INTEGER);
        CREATE TABLE IF NOT EXISTS dot_luu(
          id INTEGER PRIMARY KEY, tao_luc TEXT, doc_ids TEXT);
        """)
        self.db.commit()

    def create_tree(self, year=None):
        year = str(year or date.today().year)
        made = []
        for t in TREE:
            p = self.root / year / t
            p.mkdir(parents=True, exist_ok=True)
            made.append(str(p.relative_to(self.root)))
        return made

    def ingest(self, name: str, data: bytes, fields: dict | None = None) -> dict:
        text = extract_text(name, data)
        s = suggest(name, text)
        if fields:
            s.update({k: v for k, v in fields.items() if v})
        sha = hashlib.sha256(data).hexdigest()
        old = self.db.execute("SELECT id,ten FROM docs WHERE sha256=?", (sha,)).fetchone()
        if old:
            return {"trung": True, "id": old["id"], "ten": old["ten"], **s}
        year = (s["ngay"] or date.today().isoformat())[:4]
        folder = self.root / year / s["thu_muc"]
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / s["ten_goi_y"]
        i = 2
        while dest.exists():
            dest = folder / f"{Path(s['ten_goi_y']).stem} ({i}){Path(s['ten_goi_y']).suffix}"
            i += 1
        dest.write_bytes(data)
        cur = self.db.execute(
            "INSERT INTO docs(ten,duong_dan,loai,so_hieu,ngay,trich_yeu,han,sha256,"
            "noi_dung,tao_luc) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (dest.name, str(dest.relative_to(self.root)), s["loai"], s["so_hieu"],
             s["ngay"], s["trich_yeu"], s["han"], sha, text,
             datetime.now().isoformat(timespec="seconds")))
        self.db.execute("INSERT INTO docs_fts(rowid,ten,noi_dung) VALUES(?,?,?)",
                        (cur.lastrowid, norm(dest.name), norm(text)))
        self.db.commit()
        return {"trung": False, "id": cur.lastrowid, "ten": dest.name,
                "duong_dan": str(dest.relative_to(self.root)), **s}

    def classify_batch(self, items):
        """Bể chứa: phân loại cả loạt, đánh dấu trùng (trong loạt + đã có
        trong kho) để loại khỏi nút Lưu tất cả. items=[(tên, bytes)]."""
        seen, out = {}, []
        for name, data in items:
            sha = hashlib.sha256(data).hexdigest()
            s = suggest(name, extract_text(name, data))
            if sha in seen:
                trang = f"trùng với {seen[sha]} trong loạt, tự loại"
            elif self.db.execute("SELECT 1 FROM docs WHERE sha256=?",
                                 (sha,)).fetchone():
                trang = "đã có trong kho, tự loại"
            else:
                trang = "sẵn sàng"
                seen[sha] = name
            out.append({"ten_goc": name, "trang_thai": trang, **s})
        return out

    def ingest_batch(self, items, chieu="den"):
        """Lưu tất cả tệp sẵn sàng 1 bấm: tự vào sổ, ghi đợt để hoàn tác."""
        phan_loai = self.classify_batch(items)
        saved, doc_ids = [], []
        for (name, data), c in zip(items, phan_loai):
            if c["trang_thai"] != "sẵn sàng":
                saved.append({**c, "da_luu": False})
                continue
            r = self.ingest(name, data)
            self.add_register(chieu, r["so_hieu"], r["trich_yeu"],
                              han=r["han"], doc_id=r["id"])
            doc_ids.append(r["id"])
            saved.append({**c, "da_luu": True, "duong_dan": r["duong_dan"]})
        cur = self.db.execute(
            "INSERT INTO dot_luu(tao_luc,doc_ids) VALUES(?,?)",
            (datetime.now().isoformat(timespec="seconds"),
             json.dumps(doc_ids)))
        self.db.commit()
        return {"dot": cur.lastrowid, "tong": len(items),
                "da_luu": len(doc_ids),
                "bi_loai": len(items) - len(doc_ids), "chi_tiet": saved}

    def undo_batch(self, dot_id):
        """Hoàn tác cả đợt: xóa file, bản ghi kho, sổ và chỉ mục tìm kiếm."""
        row = self.db.execute("SELECT doc_ids FROM dot_luu WHERE id=?",
                              (dot_id,)).fetchone()
        if not row:
            return {"ok": False, "loi": "không thấy đợt lưu"}
        ids = json.loads(row["doc_ids"])
        for doc_id in ids:
            d = self.db.execute("SELECT duong_dan FROM docs WHERE id=?",
                                (doc_id,)).fetchone()
            if d:
                (self.root / d["duong_dan"]).unlink(missing_ok=True)
            self.db.execute("DELETE FROM docs_fts WHERE rowid=?", (doc_id,))
            self.db.execute("DELETE FROM so WHERE doc_id=?", (doc_id,))
            self.db.execute("DELETE FROM docs WHERE id=?", (doc_id,))
        self.db.execute("DELETE FROM dot_luu WHERE id=?", (dot_id,))
        self.db.commit()
        return {"ok": True, "da_hoan_tac": len(ids)}

    def search(self, q: str, limit=50):
        q = norm(q).strip()
        if not q:
            rows = self.db.execute(
                "SELECT id,ten,loai,so_hieu,ngay,han,xong FROM docs "
                "ORDER BY ngay DESC, id DESC LIMIT ?", (limit,))
            return [dict(r) for r in rows]
        match = " ".join(f'"{t}"*' for t in re.findall(r"[\w/.-]+", q))
        try:
            rows = self.db.execute(
                "SELECT d.id,d.ten,d.loai,d.so_hieu,d.ngay,d.han,d.xong,"
                "substr(d.noi_dung,1,240) AS trich FROM docs_fts f "
                "JOIN docs d ON d.id=f.rowid WHERE docs_fts MATCH ? "
                "ORDER BY d.ngay DESC LIMIT ?", (match, limit))
            return [dict(r) for r in rows]
        except sqlite3.OperationalError:
            return []

    def preview(self, doc_id: int):
        r = self.db.execute("SELECT * FROM docs WHERE id=?", (doc_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d.pop("sha256", None)
        return d

    def add_register(self, chieu, so_hieu="", trich_yeu="", doi_tac="",
                     ngay=None, han="", doc_id=None):
        ngay = ngay or date.today().isoformat()
        so = self.db.execute(
            "SELECT COALESCE(MAX(so),0)+1 FROM so WHERE chieu=? AND substr(ngay,1,4)=?",
            (chieu, ngay[:4])).fetchone()[0]
        cur = self.db.execute(
            "INSERT INTO so(chieu,so,ngay,so_hieu,trich_yeu,doi_tac,han,doc_id) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (chieu, so, ngay, so_hieu, trich_yeu, doi_tac, han, doc_id))
        self.db.commit()
        return {"id": cur.lastrowid, "so": so, "chieu": chieu}

    def register(self, chieu=None):
        sql = "SELECT * FROM so"
        args = ()
        if chieu:
            sql += " WHERE chieu=?"
            args = (chieu,)
        return [dict(r) for r in self.db.execute(sql + " ORDER BY ngay DESC, so DESC", args)]

    def tasks(self, today=None):
        today = today or date.today().isoformat()
        items = []
        for r in self.db.execute(
                "SELECT id,ten AS tieu_de,han FROM docs WHERE han<>'' AND xong=0"):
            items.append({**dict(r), "nguon": "van_ban"})
        for r in self.db.execute(
                "SELECT id,trich_yeu AS tieu_de,han FROM so "
                "WHERE han<>'' AND trang_thai<>'Đã xong'"):
            items.append({**dict(r), "nguon": "so"})
        out = {"qua_han": [], "hom_nay": [], "sap_toi": []}
        for it in sorted(items, key=lambda x: x["han"]):
            out["qua_han" if it["han"] < today else
                "hom_nay" if it["han"] == today else "sap_toi"].append(it)
        return out

    def mark_done(self, doc_id):
        self.db.execute("UPDATE docs SET xong=1 WHERE id=?", (doc_id,))
        self.db.commit()

    def backup(self, dest=None) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = Path(dest or self.root / f"qlvb-sao-luu-{stamp}.zip")
        self.db.commit()
        manifest = []
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(self.root.rglob("*")):
                if p.is_file() and p != dest and not p.name.endswith(("-wal", "-shm")):
                    rel = str(p.relative_to(self.root))
                    z.write(p, rel)
                    manifest.append({"file": rel,
                                     "sha256": hashlib.sha256(p.read_bytes()).hexdigest()})
            z.writestr("MANIFEST.json", json.dumps(
                {"tao_luc": stamp, "files": manifest}, ensure_ascii=False, indent=1))
        return dest
