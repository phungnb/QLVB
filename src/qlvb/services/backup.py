"""Sao lưu 1-click (.zip có manifest SHA-256), khôi phục, xuất sổ văn bản .xlsx."""
import datetime
import glob
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import time
import zipfile

from ..constants import FLOWS, VALIDITY


def create_backup(store, out_dir=None):
    out_dir = out_dir or os.path.join(store.root, "backups")
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out = os.path.join(out_dir, f"QLVB_backup_{stamp}.zip")
    tmpdb = os.path.join(tempfile.mkdtemp(prefix="qlvb_bk_"), "vault.db")
    with store.lock:
        dst = sqlite3.connect(tmpdb)
        store.db.backup(dst)
        dst.close()
        files = store.q("SELECT rel_path FROM files WHERE rel_path IS NOT NULL")
    manifest = {"created": stamp, "app": "QLVB", "files": {}}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        z.write(tmpdb, "data/vault.db")
        manifest["files"]["data/vault.db"] = _sha(tmpdb)
        for f in files:
            p = os.path.join(store.vault, *f["rel_path"].split("/"))
            if os.path.isfile(p):
                arc = "vault/" + f["rel_path"]
                z.write(p, arc, compress_type=zipfile.ZIP_STORED if p.lower().endswith((".pdf", ".jpg", ".png", ".docx", ".xlsx", ".zip")) else zipfile.ZIP_DEFLATED)
                manifest["files"][arc] = _sha(p)
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
    os.remove(tmpdb)
    with store.lock, store.tx():
        store.audit("BACKUP", None, path=out, files=len(manifest["files"]))
    return {"path": out, "files": len(manifest["files"]), "size": os.path.getsize(out)}

def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

def verify_backup(zip_path):
    bad = []
    with zipfile.ZipFile(zip_path) as z:
        man = json.loads(z.read("manifest.json"))
        for arc, sha in man["files"].items():
            h = hashlib.sha256()
            with z.open(arc) as f:
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
            if h.hexdigest() != sha:
                bad.append(arc)
    return {"ok": not bad, "bad": bad, "files": len(man["files"])}

def restore_backup(zip_path, target_root):
    """Giải nén vào một thư mục gốc TRỐNG (máy mới). Kiểm checksum trước khi giải nén."""
    v = verify_backup(zip_path)
    if not v["ok"]:
        raise ValueError(f"Gói sao lưu hỏng: {len(v['bad'])} tệp sai checksum")
    if os.path.exists(os.path.join(target_root, "data", "vault.db")):
        raise ValueError("Thư mục đích đã có dữ liệu; hãy chọn thư mục trống")
    root = os.path.abspath(target_root)
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            dest = os.path.abspath(os.path.join(root, info.filename))
            if not dest.startswith(root + os.sep):
                raise ValueError("Gói sao lưu chứa đường dẫn không hợp lệ")
        z.extractall(root)
    os.remove(os.path.join(root, "manifest.json"))
    return v

COLUMNS = [("STT", "stt", 11), ("Số, ký hiệu", "doc_number", 18), ("Ngày văn bản", "doc_date", 12),
           ("Loại văn bản", "doc_type", 14), ("Đến/Đi", "flow", 9), ("Số đến", "received_no", 9), ("Số đi", "sent_no", 9),
           ("Ngày đến", "received_date", 11), ("Nơi gửi/nhận", "issuer", 22), ("Trích yếu nội dung", "summary", 50),
           ("Người ký", "signer", 18), ("Hiệu lực", "validity", 13), ("Ngày có hiệu lực", "effective_date", 12), ("Ngày hết hiệu lực", "expiry_date", 12), ("Thư mục", "folder", 20), ("Ghi chú", "notes", 24)]

ILLEGAL_XLSX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _safe_cell(v):
    """Chữ người dùng nhập không được thành công thức Excel (=, +, -, @) hay chứa ký tự Excel cấm."""
    if not isinstance(v, str):
        return v
    v = ILLEGAL_XLSX.sub("", v)
    if v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        v = "'" + v
    return v


SEARCH_EXPORT_LIMIT = 20000


def _fmt(key, v):
    if key == "validity": return VALIDITY.get(v, v)
    if key == "flow": return FLOWS.get(v, v)
    if key in ("doc_date", "received_date", "effective_date", "expiry_date") and len(v) == 10:
        return f"{v[8:10]}/{v[5:7]}/{v[0:4]}"
    return v


def export_register(store, out_path, folder_id=None, year=None, flow=None, ids=None, title=None, subtitle="",
                    snippets=None):
    """Xuất sổ văn bản. ids: chỉ xuất các văn bản này, giữ đúng thứ tự (dùng cho xuất kết quả tìm kiếm);
    snippets: {id: {"snippet", "snippet_page"}} thêm cột trích đoạn có từ khóa."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    where, args = ["d.is_deleted=0"] if ids is None else [], []
    if ids is not None:
        rows = []
        with store.lock:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                rows += store.q(f"""SELECT d.*, fo.name AS folder FROM documents d JOIN folders fo ON fo.id=d.folder_id
                                    WHERE d.id IN ({','.join('?' * len(chunk))})""", chunk)
        pos = {x: n for n, x in enumerate(ids)}
        rows.sort(key=lambda r: pos[r["id"]])
    else:
        if folder_id:
            fids = store.subfolder_ids(folder_id)
            where.append(f"d.folder_id IN ({','.join('?' * len(fids))})"); args += fids
        if year:
            # Năm của sổ: đến theo ngày đến, đi theo ngày văn bản (thiếu ngày chính lấy ngày còn lại).
            # Văn bản không có ngày nào được cấp số theo năm nay nên cũng thuộc sổ năm nay.
            if flow == "DEN":
                expr = "substr(coalesce(nullif(d.received_date,''), d.doc_date),1,4)"
            elif flow == "DI":
                expr = "substr(coalesce(nullif(d.doc_date,''), d.received_date),1,4)"
            else:
                expr = "substr(d.doc_date,1,4)"
            if flow in ("DEN", "DI"):
                where.append(f"({expr}=? OR ({expr}='' AND ?=?))")
                args += [str(year), str(year), str(datetime.date.today().year)]
            else:
                where.append(f"{expr}=?"); args.append(str(year))
        if flow:
            where.append("d.flow=?"); args.append(flow)
        order = "d.stt"
        if flow == "DEN":
            order = "CAST(d.received_no AS INTEGER), d.stt"
        elif flow == "DI":
            order = "CAST(d.sent_no AS INTEGER), d.stt"
        with store.lock:
            rows = store.q(f"""SELECT d.*, fo.name AS folder FROM documents d JOIN folders fo ON fo.id=d.folder_id
                               WHERE {' AND '.join(where)} ORDER BY {order}""", args)
    cols = list(COLUMNS)
    if snippets:
        cols += [("Trang", "_page", 7), ("Đoạn có từ khóa", "_snip", 60)]
    wb = Workbook(); ws = wb.active; ws.title = "So van ban" if ids is None else "Ket qua tim"
    if not title:
        title = "SỔ ĐĂNG KÝ VĂN BẢN" + (f" {FLOWS.get(flow, '').upper()}" if flow else "") + (f" NĂM {year}" if year else "")
    ws.append([title]); ws["A1"].font = Font(bold=True, size=14)
    ws.append([_safe_cell(subtitle)] if subtitle else [])
    ws.append([c[0] for c in cols])
    for i, c in enumerate(cols, 1):
        ws.cell(row=3, column=i).font = Font(bold=True)
        ws.column_dimensions[ws.cell(row=3, column=i).column_letter].width = c[2]
    for r in rows:
        vals = []
        for _, key, _ in cols:
            if key == "_page":
                v = (snippets.get(r["id"]) or {}).get("snippet_page") or ""
            elif key == "_snip":
                v = ((snippets.get(r["id"]) or {}).get("snippet") or "").replace("[[", "").replace("]]", "")
            else:
                v = _fmt(key, r.get(key) or "")
            vals.append(_safe_cell(v))
        ws.append(vals)
    for row in ws.iter_rows(min_row=4):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A4"
    wb.save(out_path)
    return {"path": out_path, "rows": len(rows)}


def auto_backup_if_due(store, keep=7, hours=24):
    """Sao lưu tự động: tối đa một lần mỗi 24 giờ, giữ 7 bản gần nhất."""
    d = os.path.join(store.root, "backups")
    files = sorted(glob.glob(os.path.join(d, "QLVB_backup_*.zip")))
    if files and time.time() - os.path.getmtime(files[-1]) < hours * 3600:
        return None
    if store.stats()["total"] == 0:
        return None
    r = create_backup(store)
    files = sorted(glob.glob(os.path.join(d, "QLVB_backup_*.zip")))
    for old in files[:-keep]:
        try:
            os.remove(old)
        except OSError:
            pass
    return r
