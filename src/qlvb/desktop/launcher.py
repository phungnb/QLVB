"""Điểm vào: QLVB.exe [--root THU_MUC] [--browser] [--port N] [--no-open] [--selftest report.json]

Mặc định thư mục dữ liệu là QLVB_Data cạnh QLVB.exe (Portable). --browser mở bằng trình duyệt mặc định (dev hoặc máy
không có WebView2): khi đó kéo-thả dùng tải lên, không lấy được đường dẫn gốc. Không dùng dịch vụ mạng hay AI nào.
"""
import argparse
import logging
import os
import secrets
import socket
import threading
import time

from .. import __version__
from ..config import app_dir, default_root

log = logging.getLogger(__name__)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="QLVB", description="Phần mềm quản lý văn bản chạy trên máy")
    ap.add_argument("--root", default=None, help="Thư mục dữ liệu (mặc định: QLVB_Data cạnh QLVB.exe)")
    ap.add_argument("--browser", action="store_true", help="Mở bằng trình duyệt thay vì cửa sổ ứng dụng")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--no-open", action="store_true", help="Chỉ chạy máy chủ (kiểm thử)")
    ap.add_argument("--selftest", metavar="REPORT_JSON", help="Tự kiểm bản đóng gói rồi thoát")
    ap.add_argument("--version", action="version", version=f"QLVB {__version__}")
    return ap.parse_args(argv)


def startup_tasks(store):
    """Việc chạy nền sau khi mở: đối soát đĩa, tự hết hiệu lực, sao lưu hằng ngày. Lỗi chỉ ghi nhật ký."""
    from ..services import backup, reconcile
    for name, fn in (("Đối soát", lambda: reconcile.run(store)), ("Tự hết hiệu lực", store.expire_due),
                     ("Sao lưu tự động", lambda: backup.auto_backup_if_due(store))):
        try:
            fn()
        except Exception:
            log.exception("%s lỗi", name)


def wait_forever(thread):
    try:
        while thread.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass


def open_window(url, ctx, root):
    import webview

    from .bridge import Bridge
    bridge = Bridge()
    win = webview.create_window("QLVB - Quản lý văn bản", url, js_api=bridge, width=1440, height=900,
                                min_size=(1024, 640), text_select=True)
    bridge._window = win  # tên có "_": pywebview không duyệt vào cửa sổ (xem bridge.py)

    def on_start():
        # Kéo-thả từ Explorer: pywebview đưa đường dẫn thật vào pywebviewFullPath
        try:
            from webview.dom import DOMEventHandler

            def on_drop(e):
                files = (e.get("dataTransfer") or {}).get("files") or []
                paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
                if paths:
                    job = ctx.import_paths(paths, "COPY", None)
                    win.evaluate_js(f"window.app && app.onNativeDrop({len(paths)}, '{job['id']}')")
            win.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
        except Exception:
            log.exception("Không gắn được kéo-thả")

    # Chỉ dùng cho kiểm thử tự động bản đóng gói (tests/windows): mở cổng gỡ lỗi WebView2 trên 127.0.0.1.
    # Không bao giờ bật khi người dùng chạy bình thường vì tiến trình khác trên máy có thể điều khiển cửa sổ.
    dbg = os.environ.get("QLVB_REMOTE_DEBUG_PORT", "")
    if dbg.isdigit():
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(dbg)
        log.warning("Đang bật cổng gỡ lỗi WebView2 %s (chế độ kiểm thử)", dbg)
    # private_mode: WebView không giữ cache/cookie xuống đĩa
    webview.start(on_start, private_mode=True, storage_path=os.path.join(root, "data", "webview"))


def main(argv=None):
    a = parse_args(argv)
    if a.selftest:
        from . import selftest
        return selftest.run(a.selftest)

    root = os.path.abspath(a.root or default_root())
    os.makedirs(root, exist_ok=True)
    from ..logging_setup import setup
    setup(root)
    log.info("Khởi động QLVB %s, dữ liệu: %s", __version__, root)

    import uvicorn

    from ..api.app import create_app
    from ..services.store import Store
    from ..workers.inbox import InboxWatcher
    from ..workers.ocr import OcrWorker

    store = Store(root)
    store.purge_trash()
    ocr = OcrWorker(store, app_dir())
    ocr.start()
    inbox = InboxWatcher(store, on_import=lambda n: ocr.wake.set())
    inbox.start()
    token = secrets.token_urlsafe(24)
    port = a.port or free_port()
    app = create_app(store, token, ocr, inbox, allowed_hosts={f"127.0.0.1:{port}", f"localhost:{port}"})
    threading.Thread(target=startup_tasks, args=(store,), daemon=True, name="startup").start()

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                           access_log=False, log_config=None))
    t = threading.Thread(target=server.run, daemon=True, name="http")
    t.start()
    while not server.started:
        if not t.is_alive():
            raise SystemExit(f"Không mở được cổng {port}")
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}/#t={token}"
    print(f"QLVB đang chạy: {url}\nDữ liệu: {root}", flush=True)

    try:
        if a.no_open:
            wait_forever(t)
        elif a.browser:
            import webbrowser
            webbrowser.open(url)
            wait_forever(t)
        else:
            open_window(url, app.state.ctx, root)
    finally:
        ocr.stop()
        inbox.stop()
        server.should_exit = True
        t.join(timeout=5)
        store.close()
        log.info("Đã thoát")
