"""Điểm vào: QLVB.exe [--root THU_MUC] [--browser] [--port N]
Mặc định thư mục dữ liệu là thư mục chứa QLVB.exe (Portable). --browser mở bằng trình duyệt mặc định (dùng khi dev
hoặc máy không có WebView2): khi đó kéo-thả dùng tải lên, không lấy được đường dẫn gốc."""
import argparse, os, secrets, socket, sys, threading, time


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class Bridge:
    """Hàm Python gọi được từ JavaScript qua window.pywebview.api (hộp thoại Windows thật)."""
    def __init__(self):
        self.window = None

    def pick_folder(self):
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def pick_files(self):
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True)
        return list(r) if r else []


def main(argv=None):
    ap = argparse.ArgumentParser(prog="QLVB")
    ap.add_argument("--root", default=None, help="Thư mục dữ liệu (mặc định: cạnh QLVB.exe)")
    ap.add_argument("--browser", action="store_true", help="Mở bằng trình duyệt thay vì cửa sổ ứng dụng")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-open", action="store_true", help="Chỉ chạy máy chủ (kiểm thử)")
    ap.add_argument("--selftest", metavar="REPORT_JSON", help="Tự kiểm bản đóng gói rồi thoát")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest(a.selftest)

    root = os.path.abspath(a.root or os.path.join(app_dir(), "QLVB_Data"))
    os.makedirs(root, exist_ok=True)

    from .store import Store
    from .ocr import OcrWorker
    from .api import create_app, auto_backup_if_due
    from . import reconcile
    import uvicorn

    store = Store(root)
    store.purge_trash()
    ocr = OcrWorker(store, app_dir())
    ocr.start()
    from .inbox import InboxWatcher
    inbox = InboxWatcher(store, on_import=lambda n: ocr.wake.set())
    inbox.start()
    token = secrets.token_urlsafe(24)
    port = a.port or free_port()
    app = create_app(store, token, ocr)
    app.state.inbox = inbox
    app.state.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    def startup_tasks():
        try:
            reconcile.run(store)
        except Exception as e:
            print("Đối soát lỗi:", e)
        try:
            store.expire_due()
        except Exception as e:
            print("Tự hết hiệu lực lỗi:", e)
        try:
            auto_backup_if_due(store)
        except Exception as e:
            print("Sao lưu tự động lỗi:", e)
    threading.Thread(target=startup_tasks, daemon=True).start()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    while not server.started:
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}/#t={token}"
    print(f"QLVB đang chạy: {url}\nDữ liệu: {root}")

    if a.no_open:
        try:
            while t.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    elif a.browser:
        import webbrowser
        webbrowser.open(url)
        try:
            while t.is_alive():
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    else:
        import webview
        bridge = Bridge()
        win = webview.create_window("QLVB - Quản lý văn bản", url, js_api=bridge, width=1440, height=900,
                                    min_size=(1024, 640), text_select=True)
        bridge.window = win

        def on_start():
            # Kéo-thả từ Explorer: pywebview đưa đường dẫn thật vào pywebviewFullPath
            try:
                from webview.dom import DOMEventHandler

                def on_drop(e):
                    files = (e.get("dataTransfer") or {}).get("files") or []
                    paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
                    if paths:
                        job = app.state.import_paths(paths, "COPY", None)
                        win.evaluate_js(f"window.app && app.onNativeDrop({len(paths)}, '{job['id']}')")
                win.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
            except Exception as ex:
                print("Không gắn được kéo-thả:", ex)

        # private_mode: WebView không giữ cache/cookie xuống đĩa
        webview.start(on_start, private_mode=True, storage_path=os.path.join(root, "data", "webview"))
    ocr.stop()
    inbox.stop()
    server.should_exit = True
    store.close()


def selftest(report):
    """Chạy trên bản đóng gói: tạo kho tạm, nạp DOCX/PDF, tìm kiếm, sao lưu, xuất sổ, kiểm OCR."""
    import json, tempfile, traceback, zipfile
    out = {"ok": False, "steps": {}}
    try:
        from .store import Store
        from .ocr import OcrWorker, find_tesseract, tessdata_dir
        from . import backup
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
        import webview  # noqa: kiểm gói pywebview có trong bản đóng gói
        out["steps"]["pywebview"] = getattr(webview, "__version__", "ok")
        s.close()
        out["ok"] = out["steps"]["import"] == "ADDED" and out["steps"]["search"] == 1 and out["steps"]["backup_ok"]
    except Exception:
        out["error"] = traceback.format_exc()
    with open(report, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    main()
