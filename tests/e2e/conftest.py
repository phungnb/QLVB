"""Kiểm thử giao diện thật: chạy máy chủ QLVB trên cổng ngẫu nhiên và mở bằng Chromium (Playwright)."""
import os
import socket
import threading
import time

import pytest

pw = pytest.importorskip("playwright.sync_api", reason="Cần: pip install playwright && playwright install chromium")


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture(scope="session")
def browser():
    with pw.sync_playwright() as p:
        try:
            exe = os.environ.get("QLVB_CHROMIUM")  # tùy chọn: đường dẫn Chrome/Chromium có sẵn trên máy
            b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        except Exception as e:  # trình duyệt chưa cài
            pytest.skip(f"Không mở được Chromium: {e}")
        yield b
        b.close()


class App:
    def __init__(self, store, page, url):
        self.store, self.page, self.url = store, page, url
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        # Lỗi 4xx là API từ chối thao tác sai (đã hiện thông báo cho người dùng) -> không tính là lỗi giao diện.
        page.on("console", lambda m: self.errors.append(m.text)
                if m.type == "error" and "status of 4" not in m.text else None)
        page.on("dialog", lambda d: (self.errors.append("Hộp thoại JS bật lên: " + d.message), d.dismiss()))

    def open(self):
        self.page.goto(self.url)
        self.page.wait_for_selector("#rows", state="attached")
        self.page.wait_for_timeout(400)

    def toast(self):
        t = self.page.locator("#toast")
        t.wait_for(state="visible", timeout=4000)
        return t.inner_text()

    def reload_rows(self):
        self.page.evaluate("loadState().then(() => loadRows())")
        self.page.wait_for_timeout(400)


@pytest.fixture
def app(store, browser):
    import uvicorn

    from qlvb.api.app import create_app
    port = _free_port()
    token = "e2etoken"
    api = create_app(store, token, allowed_hosts={f"127.0.0.1:{port}"})
    server = uvicorn.Server(uvicorn.Config(api, host="127.0.0.1", port=port, log_level="error", log_config=None))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    while not server.started:
        time.sleep(0.02)
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, locale="vi-VN")
    page = ctx.new_page()
    a = App(store, page, f"http://127.0.0.1:{port}/#t={token}")
    a.open()
    yield a
    ctx.close()
    server.should_exit = True
    t.join(timeout=5)
    assert not a.errors, f"Lỗi JavaScript trên giao diện: {a.errors[:3]}"
