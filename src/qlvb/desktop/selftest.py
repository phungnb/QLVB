"""Tự kiểm bản đóng gói (QLVB.exe --selftest report.json): kho tạm, nạp DOCX, tìm, sao lưu, xuất sổ, OCR."""
import json
import os
import tempfile
import traceback
import zipfile

from ..config import app_dir


def run(report):
    """Chạy trên bản đóng gói: tạo kho tạm, nạp DOCX/PDF, tìm kiếm, sao lưu, xuất sổ, kiểm OCR."""

    out = {"ok": False, "steps": {}}
    try:
        from ..services import backup
        from ..services.store import Store
        from ..workers.ocr import OcrWorker, find_tesseract, tessdata_dir
        tmp = tempfile.mkdtemp(prefix="qlvb_selftest_")
        src = os.path.join(tmp, "src"); os.makedirs(src)
        docx = os.path.join(src, "qd.docx")
        xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
               + "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in ["Số: 125/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc điều động cán bộ"])
               + "</w:body></w:document>")
        with zipfile.ZipFile(docx, "w") as z:
            z.writestr("word/document.xml", xml)
        s = Store(os.path.join(tmp, "app"))
        r = s.import_file(docx)
        out["steps"]["import"] = r["status"]
        out["steps"]["search"] = s.list_docs(q="dieu dong")["total"]
        out["steps"]["backup_ok"] = backup.verify_backup(backup.create_backup(s)["path"])["ok"]
        out["steps"]["export_rows"] = backup.export_register(s, os.path.join(tmp, "so.xlsx"))["rows"]
        exe = find_tesseract(app_dir())
        out["steps"]["tesseract"] = exe
        out["steps"]["tessdata_vie"] = bool(exe and tessdata_dir(exe))
        if exe:
            from PIL import Image, ImageDraw, ImageFont
            img = Image.new("L", (1400, 300), 255); d = ImageDraw.Draw(img)
            font = None
            for fp in (r"C:\Windows\Fonts\times.ttf", r"C:\Windows\Fonts\arial.ttf"):
                if os.path.isfile(fp):
                    font = ImageFont.truetype(fp, 48); break
            d.text((40, 100), "Quyết định điều động cán bộ", font=font, fill=0)
            png = os.path.join(src, "scan.png"); img.save(png)
            r2 = s.import_file(png)
            w = OcrWorker(s, app_dir())
            f = s.q1("SELECT * FROM files WHERE document_id=?", (r2["document_id"],))
            w.process(f)
            out["steps"]["ocr_text"] = s.file_text(f["id"])[:200]
            out["steps"]["ocr_search"] = s.list_docs(q="dieu dong can bo")["total"]
        import webview  # noqa: F401 (kiểm gói pywebview có trong bản đóng gói)
        out["steps"]["pywebview"] = getattr(webview, "__version__", "ok")
        s.close()
        out["ok"] = out["steps"]["import"] == "ADDED" and out["steps"]["search"] == 1 and out["steps"]["backup_ok"]
    except Exception:
        out["error"] = traceback.format_exc()
    with open(report, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return 0 if out["ok"] else 1
