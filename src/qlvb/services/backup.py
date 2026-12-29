"""Sao lưu 1-click (.zip có manifest SHA-256), khôi phục, xuất sổ văn bản .xlsx."""
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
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

def _unsafe_arc(arc):
    """Đường dẫn trong gói phải nằm gọn trong thư mục đích: không tuyệt đối, không '..',
    không ổ đĩa Windows, không dấu gạch ngược."""
    return (not arc or arc.startswith(("/", "\\")) or "\\" in arc or re.match(r"^[A-Za-z]:", arc)
            or ".." in arc.split("/") or arc == "manifest.json")


def verify_backup(zip_path):
    """Kiểm gói sao lưu trước khi khôi phục.

    Gói sai cấu trúc (không phải zip, thiếu/hỏng manifest.json, thiếu tệp trong gói,
    chứa tệp lạ hoặc đường dẫn nguy hiểm) -> ValueError tiếng Việt nêu rõ tên tệp.
    Tệp sai checksum -> trả về {"ok": False, "bad": [tên tệp hỏng...]} để giao diện hiện rõ.
    """
    if not zip_path or not str(zip_path).strip():
        raise ValueError("Hãy chọn gói sao lưu")
    if not os.path.isfile(zip_path):
        raise ValueError(f"Không tìm thấy gói sao lưu: {zip_path}")
    try:
        z = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError):
        raise ValueError(f"Gói sao lưu hỏng hoặc không phải tệp .zip: {os.path.basename(str(zip_path))}")
    with z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
        if len(names) != len(set(names)):
            dup = next(n for n in names if names.count(n) > 1)
            raise ValueError(f"Gói sao lưu chứa tệp trùng lặp: {dup}")
        if "manifest.json" not in names:
            raise ValueError("Gói sao lưu thiếu tệp manifest.json (danh mục kiểm tra), không khôi phục được")
        try:
            man = json.loads(z.read("manifest.json"))
        except (ValueError, UnicodeDecodeError, zipfile.BadZipFile, RuntimeError):
            raise ValueError("Tệp manifest.json trong gói sao lưu bị hỏng, không đọc được")
        files = man.get("files") if isinstance(man, dict) else None
        if not isinstance(files, dict) or not files:
            raise ValueError("Tệp manifest.json trong gói sao lưu không có danh mục tệp")
        for arc in files:
            if _unsafe_arc(arc):
                raise ValueError(f"Gói sao lưu chứa đường dẫn không hợp lệ: {arc}")
        for arc in files:
            if arc not in names:
                raise ValueError(f"Gói sao lưu thiếu tệp {arc} (có trong manifest.json nhưng không có trong gói)")
        extra = [n for n in names if n != "manifest.json" and n not in files]
        if extra:
            raise ValueError(f"Gói sao lưu chứa tệp không có trong manifest.json: {extra[0]}")
        if "data/vault.db" not in files:
            raise ValueError("Gói sao lưu thiếu tệp dữ liệu data/vault.db, không phải gói sao lưu QLVB")
        bad = []
        for arc, sha in files.items():
            info = z.getinfo(arc)
            if info.flag_bits & 0x1 or (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"Gói sao lưu chứa tệp không khôi phục được (mã hóa hoặc liên kết): {arc}")
            h = hashlib.sha256()
            try:
                with z.open(arc) as f:
                    for b in iter(lambda: f.read(1 << 20), b""):
                        h.update(b)
            except (zipfile.BadZipFile, RuntimeError, OSError):
                bad.append(arc)
                continue
            if not isinstance(sha, str) or h.hexdigest() != sha.lower():
                bad.append(arc)
    return {"ok": not bad, "bad": bad, "files": len(files), "created": man.get("created", "")}


def list_backups(store):
    """Các gói sao lưu trong thư mục backups của kho, mới nhất trước."""
    d = os.path.join(store.root, "backups")
    out = []
    for p in glob.glob(os.path.join(d, "*.zip")):
        try:
            st = os.stat(p)
        except OSError:
            continue
        out.append({"path": p, "name": os.path.basename(p), "size": st.st_size, "_mtime": st.st_mtime,
                    "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M")})
    out.sort(key=lambda x: x.pop("_mtime"), reverse=True)
    return out


def _inside(child, parent):
    child, parent = os.path.normcase(os.path.abspath(child)), os.path.normcase(os.path.abspath(parent))
    return child == parent or child.startswith(parent + os.sep)


def restore_backup(zip_path, target_root, current_root=None):
    """Khôi phục vào thư mục MỚI (hoặc trống hẳn). Kiểm checksum trước, không ghi đè
    thư mục đã có dữ liệu và không khôi phục vào trong kho đang dùng."""
    if not target_root or not str(target_root).strip():
        raise ValueError("Hãy nhập thư mục đích để khôi phục")
    root = os.path.abspath(str(target_root).strip())
    if current_root and (_inside(root, current_root) or _inside(current_root, root)):
        raise ValueError("Thư mục đích nằm trong kho đang dùng (hoặc chứa kho đang dùng). "
                         "Hãy chọn một thư mục mới ở nơi khác để không ghi đè dữ liệu hiện tại.")
    if os.path.isfile(root):
        raise ValueError(f"Thư mục đích đang là một tệp, không phải thư mục: {root}")
    if os.path.isdir(root) and os.listdir(root):
        raise ValueError("Thư mục đích đã có dữ liệu; hãy chọn thư mục mới hoặc thư mục trống hẳn "
                         "để không ghi đè dữ liệu cũ.")
    v = verify_backup(zip_path)
    if not v["ok"]:
        raise ValueError("Gói sao lưu hỏng, các tệp sai checksum: " + ", ".join(v["bad"])
                         + ". Không khôi phục để tránh mất dữ liệu.")
    parent = os.path.dirname(root) or os.sep
    try:
        os.makedirs(parent, exist_ok=True)
        staging = tempfile.mkdtemp(prefix=".qlvb_khoi_phuc_", dir=parent)
    except OSError:
        raise ValueError(f"Không tạo được thư mục đích: {root}. Hãy kiểm tra lại đường dẫn và quyền ghi.")
    try:
        with zipfile.ZipFile(zip_path) as z:
            man = json.loads(z.read("manifest.json"))
            for arc in man["files"]:
                dest = os.path.abspath(os.path.join(staging, *arc.split("/")))
                if not dest.startswith(os.path.abspath(staging) + os.sep):
                    raise ValueError(f"Gói sao lưu chứa đường dẫn không hợp lệ: {arc}")
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with z.open(arc) as src_f, open(dest, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f, 1 << 20)
        if os.path.isdir(root):  # thư mục trống có sẵn: chuyển từng mục vào
            for name in os.listdir(staging):
                os.replace(os.path.join(staging, name), os.path.join(root, name))
            os.rmdir(staging)
        else:
            os.replace(staging, root)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)  # chỉ dọn bản sao dở dang do chính lần khôi phục này tạo
        raise
    return {**v, "path": root, "target": root}


def restore_backup_to(store, zip_path, target_root):
    """Khôi phục từ giao diện: chặn đích trong kho đang dùng và ghi nhật ký RESTORE_BACKUP."""
    r = restore_backup(zip_path, target_root, current_root=store.root)
    with store.lock, store.tx():
        store.audit("RESTORE_BACKUP", None, path=str(zip_path), target=r["target"], files=r["files"])
    return r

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
