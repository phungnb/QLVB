"""OCR nền bằng Tesseract (tiếng Việt). Tìm tesseract.exe đóng gói kèm (thư mục tesseract/ cạnh ứng dụng)
hoặc trong PATH. Không có Tesseract: tệp chuyển sang NO_ENGINE, không chặn gì khác."""
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading

log = logging.getLogger(__name__)

def find_tesseract(app_dir):
    cands = [os.path.join(app_dir, "tesseract", "tesseract.exe"), os.path.join(app_dir, "tesseract", "tesseract")]
    if sys.platform == "win32":
        cands.append(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    for c in cands:
        if os.path.isfile(c):
            return c
    return shutil.which("tesseract")

def tessdata_dir(exe):
    d = os.path.join(os.path.dirname(exe), "tessdata")
    return d if os.path.isfile(os.path.join(d, "vie.traineddata")) else None

class OcrWorker(threading.Thread):
    def __init__(self, store, app_dir, dpi=200):
        super().__init__(daemon=True, name="ocr")
        self.store, self.dpi = store, dpi
        self.exe = find_tesseract(app_dir)
        self.tessdata = tessdata_dir(self.exe) if self.exe else None
        self.stop_evt = threading.Event()
        self.wake = threading.Event()

    def stop(self):
        self.stop_evt.set(); self.wake.set()

    def run(self):
        s = self.store
        with s.lock, s.tx():
            s.db.execute("UPDATE files SET ocr_status='PENDING' WHERE ocr_status='RUNNING'")
        while not self.stop_evt.is_set():
            with s.lock:
                f = s.q1("""SELECT f.* FROM files f JOIN documents d ON d.id=f.document_id
                            WHERE f.ocr_status='PENDING' AND d.is_deleted=0 ORDER BY f.id LIMIT 1""")
            if not f:
                self.wake.wait(5); self.wake.clear(); continue
            if not self.exe:
                with s.lock, s.tx():
                    s.db.execute("UPDATE files SET ocr_status='NO_ENGINE' WHERE ocr_status='PENDING'")
                continue
            try:
                self.process(f)
            except Exception as e:
                log.exception("OCR lỗi tệp %s", f["id"])
                with s.lock, s.tx():
                    s.db.execute("UPDATE files SET ocr_status='FAILED', ocr_progress=? WHERE id=?", (str(e)[:200], f["id"]))

    def _ocr_image(self, png_path):
        cmd = [self.exe, png_path, "stdout", "-l", "vie", "--psm", "3"]
        if self.tessdata:
            cmd += ["--tessdata-dir", self.tessdata]
        kw = {}
        if sys.platform == "win32":
            kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        r = subprocess.run(cmd, capture_output=True, timeout=300, **kw)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.decode("utf-8", "ignore")[-200:])
        return r.stdout.decode("utf-8", "ignore")

    def process(self, f):
        s = self.store
        path = s.abs_path(f)
        with s.lock, s.tx():
            s.db.execute("UPDATE files SET ocr_status='RUNNING', ocr_progress='' WHERE id=?", (f["id"],))
        tmp = tempfile.mkdtemp(prefix="qlvb_ocr_")
        try:
            ext = (f["ext"] or "").lower()
            if ext == ".pdf":
                import pypdfium2 as pdfium
                pdf = pdfium.PdfDocument(path)
                parts = []
                n = len(pdf)
                for i in range(n):
                    if self.stop_evt.is_set():
                        return
                    page = pdf[i]
                    tp = page.get_textpage(); t = tp.get_text_range() or ""; tp.close()
                    if len(t.strip()) >= 25:
                        parts.append(t)
                    else:
                        img = page.render(scale=self.dpi / 72).to_pil()
                        p = os.path.join(tmp, f"p{i}.png"); img.save(p)
                        parts.append(self._ocr_image(p)); os.remove(p)
                    page.close()
                    with s.lock, s.tx():
                        s.db.execute("UPDATE files SET ocr_progress=? WHERE id=?", (f"{i + 1}/{n}", f["id"]))
                pdf.close()
                text = "\f".join(parts)  # \f = ngắt trang
            else:
                text = self._ocr_image(path)
            with s.lock, s.tx():
                s.db.execute("UPDATE files SET ocr_status='DONE', ocr_progress='' WHERE id=?", (f["id"],))
                s._store_text(f["id"], text)
                d = s.q1("SELECT id, current_file_id, summary FROM documents WHERE id=?", (f["document_id"],))
                if d["current_file_id"] == f["id"]:
                    from ..services.extract import suggest_meta
                    sug = suggest_meta(f["orig_name"] or "", text)
                    doc = s.get_doc(d["id"])
                    upd = {k: v for k, v in sug.items() if not doc.get(k) or (k == "summary" and doc["summary"] == os.path.splitext(f["orig_name"] or "")[0])}
                    if upd:
                        sets = ",".join(f"{k}=?" for k in upd)
                        s.db.execute(f"UPDATE documents SET {sets} WHERE id=?", (*upd.values(), d["id"]))
                    s._reindex(d["id"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
