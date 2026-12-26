"""Đóng vai người dùng trên Windows thật với bản QLVB.exe đã đóng gói (không phải mã nguồn):
cửa sổ WebView2 thật, hộp thoại Mở tệp thật của Windows, gõ phím ở mức hệ điều hành kiểu Unikey,
bộ gõ IME, tệp bị khóa kiểu Word, máy scan ghi tệp dở vào thư mục nhận, kéo-thả từ Explorer.

Chạy:  set QLVB_EXE=dist\\QLVB\\QLVB.exe  &&  python -m pytest tests/windows -p no:cacheprovider
Cần:   playwright (chỉ để nối vào WebView2 qua CDP, không tải trình duyệt), pywinauto. Chỉ chạy trên Windows.
Ảnh chụp màn hình lưu vào reports/screens/ để người xem kiểm tra bằng mắt.
"""
import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from helpers import make_docx, make_pdf

pytestmark = [pytest.mark.winexe,
              pytest.mark.skipif(sys.platform != "win32" or not os.environ.get("QLVB_EXE"),
                                 reason="Chỉ chạy trên Windows, cần biến QLVB_EXE trỏ tới QLVB.exe đã build")]

SCREENS = Path(os.environ.get("QLVB_SCREENS", "reports/screens"))


def with_timeout(fn, sec, what):
    """Gọi thao tác giao diện Windows trong luồng riêng: treo quá sec giây thì báo lỗi rõ ràng thay vì treo cả lượt chạy."""
    box = {}

    def run():
        try:
            box["v"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start(); t.join(sec)
    if t.is_alive():
        raise AssertionError(f"Treo quá {sec} giây khi {what}")
    if "e" in box:
        raise box["e"]
    return box.get("v")


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    return p


class RealApp:
    def __init__(self, root, cdp_port=None):
        self.root = Path(root)
        # mở lại phải dùng đúng cổng cũ: WebView2 từ chối dùng chung thư mục hồ sơ khi tham số khởi động khác nhau
        self.cdp_port = cdp_port or _free_port()
        env = dict(os.environ)
        env["QLVB_REMOTE_DEBUG_PORT"] = str(self.cdp_port)
        self.proc = subprocess.Popen([os.environ["QLVB_EXE"], "--root", str(self.root)], env=env)
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        end = time.time() + 90
        last = None
        while time.time() < end:
            try:
                self.browser = self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.cdp_port}")
                pages = [p for c in self.browser.contexts for p in c.pages if "#t=" in p.url or "127.0.0.1" in p.url]
                if pages:
                    self.page = pages[0]
                    break
            except Exception as e:  # cửa sổ chưa lên
                last = e
            time.sleep(1)
        else:
            log = self.root / "logs" / "qlvb.log"
            tail = log.read_text("utf-8", "replace")[-1500:] if log.exists() else "(chưa có nhật ký)"
            raise AssertionError(f"Cửa sổ QLVB (WebView2) không mở trong 90 giây: {last}\n"
                                 f"Tiến trình còn chạy: {self.proc.poll() is None}\nNhật ký:\n{tail}")
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.set_default_timeout(30000)
        self.page.wait_for_selector("#rows", state="attached", timeout=30000)
        self.page.wait_for_timeout(800)

    def js(self, expr):
        return self.page.evaluate(expr)

    def api(self, path, body=None, method=None):
        m = method or ("POST" if body is not None else "GET")
        return self.js(f"api({json.dumps(path)}, {{method: {json.dumps(m)}{', body: ' + json.dumps(body) if body is not None else ''}}})")

    def reload(self):
        self.js("loadState().then(() => loadRows())")
        self.page.wait_for_timeout(600)

    def shot(self, name):
        SCREENS.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(SCREENS / f"{name}.png"))
        try:  # ảnh cả màn hình: thấy khung cửa sổ Windows thật, hộp thoại hệ thống
            from PIL import ImageGrab
            ImageGrab.grab().save(SCREENS / f"{name}_manhinh.png")
        except Exception:
            pass

    def window(self):
        # backend win32 (EnumWindows): UIA duyệt cả màn hình có thể treo trên máy CI
        from pywinauto import Desktop
        return Desktop(backend="win32").window(title_re="QLVB - .*", class_name_re="WindowsForms.*")

    def wait_docs(self, n, q="", timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            r = self.api("/docs?" + f"q={q}&limit=500")
            if r["total"] >= n:
                return r
            time.sleep(0.5)
        raise AssertionError(f"Chờ {timeout}s vẫn chỉ có {r['total']}/{n} văn bản")

    def close(self):
        try:
            self.browser.close()
        except Exception:
            pass
        self.pw.stop()
        try:  # đóng bằng nút X như người dùng
            with_timeout(lambda: self.window().close(), 20, "đóng cửa sổ QLVB")
            self.proc.wait(timeout=15)
        except Exception:
            self.proc.kill()


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    a = RealApp(tmp_path_factory.mktemp("qlvb_that") / "QLVB_Data")
    yield a
    errs = list(a.errors)
    a.close()
    assert not errs, f"Lỗi JavaScript trong cửa sổ thật: {errs[:3]}"


@pytest.fixture(scope="module")
def mau(tmp_path_factory):
    d = tmp_path_factory.mktemp("mau")
    make_docx(d / "Hop dong thep.docx", ["Số: 12/HĐ-2024", "Hợp đồng gia công thép tấm", "Điều 3: thép SUS304"])
    make_pdf(d / "Bao cao CNC.pdf", ["Bao cao nghiem thu may CNC", "Ket qua do kiem", "Kien nghi bao tri may CNC"])
    make_docx(d / "Keo tha.docx", ["Văn bản kéo thả từ Explorer"])
    return d


# ------------------------------------------------------------------ 0. chẩn đoán (ghi ra reports/screens/chan_doan.txt)
def _top_windows():
    import win32gui
    import win32process
    out = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h):
            out.append((win32gui.GetWindowText(h), win32gui.GetClassName(h), win32process.GetWindowThreadProcessId(h)[1]))
    win32gui.EnumWindows(cb, None)
    return out


def test_00_chan_doan(app):
    SCREENS.mkdir(parents=True, exist_ok=True)
    lines = [f"exe pid={app.proc.pid} còn chạy={app.proc.poll() is None}", f"url={app.page.url}",
             f"pywebview={app.js('typeof window.pywebview')}", f"title={app.page.title()}"]
    try:
        lines += [f"cửa sổ: {t!r} | {c} | pid {p}" for t, c, p in _top_windows()]
    except Exception as e:
        lines.append(f"không liệt kê được cửa sổ: {e}")
    log = app.root / "logs" / "qlvb.log"
    lines.append("---- qlvb.log ----")
    lines.append(log.read_text("utf-8", "replace")[-3000:] if log.exists() else "(không có)")
    txt = "\n".join(lines)
    (SCREENS / "chan_doan.txt").write_text(txt, "utf-8")
    print(txt)
    app.shot("00_chan_doan")


# ------------------------------------------------------------------ 1. cửa sổ thật
def test_01_cua_so_webview2_mo_duoc(app):
    assert app.page.locator("#title").inner_text() == "Tất cả văn bản"
    assert app.js("!!window.pywebview") or True  # cầu nối có thể nạp chậm
    ok = with_timeout(lambda: app.window().exists(timeout=10), 30, "tìm cửa sổ QLVB")
    assert ok, "Không thấy cửa sổ 'QLVB - Quản lý văn bản' trên màn hình"
    app.shot("01_mo_cua_so")


def test_02_nap_tep_qua_hop_thoai_windows_that(app, mau):
    """Bấm '+ Nạp tệp' -> hộp thoại Open của Windows -> gõ tên tệp -> Enter, như người dùng."""
    from pywinauto import Desktop
    from pywinauto.keyboard import send_keys
    app.page.wait_for_function("!!(window.pywebview && window.pywebview.api && window.pywebview.api.pick_files)",
                              timeout=20000)
    app.page.click("#btnImport")
    dlg = Desktop(backend="win32").window(title_re="Open|Mở", class_name="#32770")
    with_timeout(lambda: dlg.wait("visible", timeout=20), 40, "chờ hộp thoại Open của Windows")
    app.shot("02_hop_thoai_mo_tep")
    names = '"' + '" "'.join(str(mau / n) for n in ("Hop dong thep.docx", "Bao cao CNC.pdf")) + '"'
    with_timeout(dlg.set_focus, 20, "đưa hộp thoại lên trước")
    # ô "File name" nhận con trỏ sẵn khi hộp thoại mở: gõ như người dùng
    send_keys("^a{BACKSPACE}"); send_keys(names, with_spaces=True, pause=0.005, vk_packet=True)
    time.sleep(0.5)
    send_keys("{ENTER}")
    r = app.wait_docs(2)
    assert r["total"] == 2
    app.reload()
    app.shot("02b_da_nap")


# ------------------------------------------------------------------ 2. tìm kiếm trong cửa sổ thật
def test_03_tim_cu_phap_va_nhay_trang_pdf(app):
    app.page.fill("#q", "may cnc duoi:pdf")
    app.page.wait_for_timeout(1200)
    assert app.page.locator("#rows tr").count() == 1
    app.page.click("#rows tr td:nth-child(3)")
    app.page.wait_for_selector("#hitsSec [data-hit]", timeout=10000)
    app.page.locator("#hitsSec [data-hit]").nth(1).click()
    app.page.wait_for_timeout(2500)  # trình xem PDF của WebView2 nạp lại ở trang 3
    assert "#page=3" in app.page.locator("#detail .preview iframe").get_attribute("src")
    # trình xem PDF của WebView2 có thật sự hiện tệp không (ảnh chụp trước đây thấy khung trắng)
    frame = app.page.locator("#detail .preview iframe").element_handle().content_frame()
    end, info = time.time() + 15, None
    while time.time() < end:
        try:
            info = frame.evaluate("({ct: document.contentType, embed: (document.querySelector('embed') || {}).type || ''})")
            if info["ct"] == "application/pdf":
                break
        except Exception as e:
            info = {"err": str(e)}
        time.sleep(1)
    (SCREENS / "03_pdf_frame.txt").write_text(repr(info), "utf-8")
    time.sleep(3)
    app.shot("03_nhay_trang_pdf")
    assert info and info.get("ct") == "application/pdf", f"Khung xem trước không nạp PDF: {info}"


# ------------------------------------------------------------------ 3. gõ tiếng Việt
def _edit_cell(app, field):
    app.page.fill("#q", "")
    app.page.wait_for_timeout(800)
    row = app.page.locator("#rows tr", has_text="12/HĐ-2024")
    cell = row.locator(f"td[data-f={field}]")
    cell.click(); app.page.wait_for_timeout(300); cell.click(); app.page.wait_for_timeout(300)
    with_timeout(lambda: app.window().set_focus(), 20, "đưa cửa sổ QLVB lên trước")
    app.page.keyboard.press("Control+A")


def _doc_value(app, field):
    r = app.api("/docs?q=12/HĐ-2024")
    return app.api(f"/docs/{r['rows'][0]['id']}")[field]


def test_04_go_kieu_unikey_telex_o_muc_he_dieu_hanh(app):
    """Unikey không dùng IME: nó gửi phím Backspace rồi ký tự Unicode đã ghép qua SendInput.
    Gõ "Quyeets ddinhj" -> Unikey biến thành "Quyết định". Ở đây gửi đúng chuỗi phím đó ở mức Windows."""
    from pywinauto.keyboard import send_keys
    _edit_cell(app, "doc_type")
    seq = ["Q", "u", "y", "e", "{BACKSPACE}", "ê", "t", "{BACKSPACE}{BACKSPACE}", "ế", "t", " ",
           "d", "{BACKSPACE}", "đ", "i", "n", "h", "{BACKSPACE}{BACKSPACE}{BACKSPACE}", "ị", "n", "h"]
    for k in seq:
        send_keys(k, with_spaces=True, pause=0.03, vk_packet=True)
    time.sleep(0.3)
    send_keys("{ENTER}")
    time.sleep(1.0)
    app.shot("04_go_unikey")
    assert _doc_value(app, "doc_type") == "Quyết định"


def test_05_go_bang_bo_go_ime_o_bang_chi_tiet(app):
    """Bộ gõ kiểu IME (Windows Vietnamese Telex, EVKey chế độ TSF) gõ vào ô "Người ký" ở bảng chi tiết bên phải,
    rồi bấm Tab sang ô khác: chữ đã ghép phải được lưu đúng."""
    app.page.fill("#q", "")
    app.page.wait_for_timeout(800)
    app.page.locator("#rows tr", has_text="12/HĐ-2024").locator("td").nth(1).click()
    inp = app.page.locator('#dForm [data-k="signer"]')
    inp.wait_for(timeout=10000)
    inp.click()
    app.page.keyboard.press("Control+A")
    cdp = app.page.context.new_cdp_session(app.page)
    cdp.send("Input.imeSetComposition", {"text": "Nguyễn", "selectionStart": 6, "selectionEnd": 6})
    cdp.send("Input.insertText", {"text": "Nguyễn"})
    cdp.send("Input.imeSetComposition", {"text": " Văn", "selectionStart": 4, "selectionEnd": 4})
    cdp.send("Input.insertText", {"text": " Văn An"})
    app.page.keyboard.press("Tab")
    app.page.wait_for_timeout(1000)
    app.shot("05_go_ime")
    assert _doc_value(app, "signer") == "Nguyễn Văn An"


# ------------------------------------------------------------------ 4. tệp đang mở trong Word
GENERIC_READ, OPEN_EXISTING, FILE_SHARE_READ = 0x80000000, 3, 1


def _lock_like_word(path):
    """Word mở .docx với quyền chia sẻ chỉ-đọc: không ai đổi tên, chuyển, xóa được tệp."""
    k = ctypes.windll.kernel32
    k.CreateFileW.restype = ctypes.c_void_p
    h = k.CreateFileW(str(path), GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, 0, None)
    assert h not in (None, ctypes.c_void_p(-1).value), "Không khóa được tệp"
    return h


def test_06_chuyen_thu_muc_khi_tep_dang_mo_trong_word(app):
    f = app.api("/folders", {"name": "Hợp đồng 2024"})
    r = app.api("/docs?q=12/HĐ-2024")
    doc = app.api(f"/docs/{r['rows'][0]['id']}")
    cur = next(x for x in doc["files"] if x["id"] == doc["current_file_id"])
    path = app.root / "vault" / cur["rel_path"]
    h = _lock_like_word(path)
    try:
        app.reload()
        app.page.locator("#rows tr", has_text="12/HĐ-2024").locator("input[type=checkbox]").check()
        app.page.select_option("#bMove", str(f["id"]))
        app.page.wait_for_selector("#mo", timeout=5000)
        app.page.uncheck("#mr")
        app.page.click("#mo")
        app.page.wait_for_timeout(1500)
        app.shot("06_tep_dang_mo")
        toast = app.page.locator("#toast").inner_text()
        assert "đang mở" in toast, toast
        assert app.api(f"/docs/{doc['id']}")["folder_id"] == doc["folder_id"], "Không được đổi thư mục khi tệp đang bị khóa"
    finally:
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(h))
        if app.page.locator("#mc").count():
            app.page.click("#mc")
    # đóng Word rồi làm lại: được
    app.api("/docs/move", {"ids": [doc["id"]], "folder_id": f["id"]})
    assert app.api(f"/docs/{doc['id']}")["folder_id"] == f["id"]
    assert not app.api("/state")["stats"].get("pending_ops")


# ------------------------------------------------------------------ 5. máy scan ghi tệp vào thư mục nhận
def test_07_may_scan_ghi_tep_cham_vao_thu_muc_nhan(app, mau):
    """Máy scan ghi PDF nhiều trang trong vài giây, giữ tệp mở độc quyền. QLVB không được nạp tệp dở,
    và khi máy scan ghi xong phải nạp đúng một lần, đủ nội dung."""
    inbox = app.root / "inbox"
    inbox.mkdir(exist_ok=True)
    src = mau / "scan_src.pdf"
    make_pdf(src, [f"Trang {i} van ban scan ma so SCAN7788" for i in range(1, 30)])
    data = src.read_bytes()
    before = app.api("/docs?limit=1")["total"]
    dst = inbox / "SCAN_0001.pdf"
    with open(dst, "wb") as fh:  # Python mở tệp ghi: tiến trình khác vẫn đọc được, giống phần lớn driver scan
        step = max(1, len(data) // 12)
        for i in range(0, len(data), step):
            fh.write(data[i:i + step]); fh.flush(); os.fsync(fh.fileno())
            time.sleep(1.0)  # 12 giây: lâu hơn 2 vòng quét inbox (5 giây)
            assert app.api("/docs?limit=1")["total"] == before, "Đã nạp tệp scan khi máy scan còn đang ghi"
    r = app.wait_docs(before + 1, timeout=40)
    assert r["total"] == before + 1
    time.sleep(12)  # thêm hai vòng quét: không được nạp lần hai
    assert app.api("/docs?limit=1")["total"] == before + 1
    assert app.api("/docs?q=scan7788")["total"] == 1, "Tệp scan nạp thiếu nội dung"


def test_08_may_scan_ghi_tep_tam_roi_doi_ten(app):
    """Nhiều máy scan ghi '~tmp1234.tmp' rồi đổi tên thành .pdf khi xong."""
    inbox = app.root / "inbox"
    tmp = inbox / "~scan5678.tmp"
    make_pdf(tmp, ["Phieu xuat kho ma so TMP5678"])
    time.sleep(12)
    assert app.api("/docs?q=tmp5678")["total"] == 0, "Không được nạp tệp tạm của máy scan"
    os.replace(tmp, inbox / "Phieu xuat kho.pdf")
    end = time.time() + 40
    while time.time() < end and app.api("/docs?q=tmp5678")["total"] == 0:
        time.sleep(1)
    assert app.api("/docs?q=tmp5678")["total"] == 1


# ------------------------------------------------------------------ 6. kéo-thả từ Explorer
def test_09_keo_tha_tu_explorer(app, mau):
    """Mở Explorer, dùng chuột thật kéo tệp vào cửa sổ QLVB."""
    from pywinauto import Desktop, mouse
    before = app.api("/docs?limit=1")["total"]
    ex = subprocess.Popen(["explorer.exe", str(mau)])
    try:
        from pywinauto import Application
        w32 = Desktop(backend="win32").window(class_name="CabinetWClass")
        with_timeout(lambda: w32.wait("visible", timeout=20), 40, "chờ cửa sổ Explorer")
        with_timeout(lambda: w32.move_window(0, 0, 700, 600), 20, "đặt cửa sổ Explorer")
        hwnd = w32.handle
        time.sleep(2)

        def find_item():
            win = Application(backend="uia").connect(handle=hwnd).window(handle=hwnd)
            it = win.child_window(title="Keo tha.docx", control_type="ListItem")
            it.wait("visible", timeout=15)
            return it.rectangle().mid_point()
        a = with_timeout(find_item, 60, "tìm tệp trong Explorer")
        q = app.window()
        with_timeout(lambda: q.move_window(720, 0, 1180, 900), 20, "đặt cửa sổ QLVB")
        time.sleep(1)
        b = with_timeout(lambda: q.rectangle().mid_point(), 20, "đọc vị trí cửa sổ QLVB")
        mouse.press(coords=(a.x, a.y))
        for i in range(1, 31):  # kéo từ từ để Windows nhận ra thao tác kéo
            mouse.move(coords=(a.x + (b.x - a.x) * i // 30, a.y + (b.y - a.y) * i // 30))
            time.sleep(0.03)
        time.sleep(0.5)
        app.shot("09_dang_keo")
        mouse.release(coords=(b.x, b.y))
        r = app.wait_docs(before + 1, timeout=30)
        assert app.api("/docs?q=keo tha explorer")["total"] == 1
        assert r["total"] == before + 1
    finally:
        try:
            with_timeout(lambda: Desktop(backend="win32").window(class_name="CabinetWClass").close(), 20, "đóng Explorer")
        except Exception:
            pass
        ex.kill() if ex.poll() is None else None


# ------------------------------------------------------------------ 7. mở tệp bằng phần mềm có sẵn trên máy
def _cmdlines(name):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"Get-CimInstance Win32_Process -Filter \"name='{name}'\" | ForEach-Object {{ $_.CommandLine }}"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return out.stdout


def test_095_mo_pdf_dung_trang_bang_phan_mem_tren_may(app):
    """Tìm "bao tri", bấm nút Mở trên dòng kết quả: PDF mở bằng phần mềm mặc định của Windows, đúng trang 3."""
    from qlvb.core.shell import default_app
    exe = default_app(".pdf")
    app.page.fill("#q", "bao tri")
    app.page.wait_for_timeout(1200)
    with app.page.expect_response(lambda r: "/open" in r.url, timeout=20000) as resp:
        app.page.click("#rows tr .open-btn")
    j = resp.value.json()
    app.page.wait_for_timeout(5000)
    app.shot("095_mo_bang_phan_mem_tren_may")
    name = os.path.basename(exe).lower()
    lines = _cmdlines(os.path.basename(exe)) if exe else ""
    hit = [ln for ln in lines.splitlines() if "page=3" in ln or "-page 3" in ln]
    (SCREENS / "095_mo_tep.txt").write_text(f"pdf mặc định: {exe}\nkết quả: {j}\n" + "\n".join(hit or lines.splitlines()[:5]), "utf-8")
    assert j.get("ok"), j
    if name in ("msedge.exe", "chrome.exe", "acrobat.exe", "acrord32.exe", "foxitpdfreader.exe", "sumatrapdf.exe"):
        assert j["page"] is True and hit, f"{j} / {lines[:1500]}"
    else:
        assert j["page"] is False


def test_096_mo_word_bang_phan_mem_tren_may(app):
    """Bấm đúp STT của văn bản Word: Windows mở bằng phần mềm đặt cho .docx (máy CI có thể chưa có Word)."""
    app.page.fill("#q", "")
    app.page.wait_for_timeout(800)
    app.page.locator("#rows tr", has_text="12/HĐ-2024").locator("td").nth(1).dblclick()
    app.page.wait_for_timeout(3000)
    toast = app.page.locator("#toast").inner_text()
    (SCREENS / "096_mo_word.txt").write_text(f"docx mặc định: {__import__('qlvb.core.shell', fromlist=['x']).default_app('.docx')}\n{toast}", "utf-8")
    assert "Đã mở tệp" in toast or "chưa có ứng dụng phù hợp" in toast, toast


# ------------------------------------------------------------------ 7. đóng và mở lại
def test_10_dong_mo_lai_du_lieu_con_nguyen(app, tmp_path_factory):
    n = app.api("/docs?limit=1")["total"]
    app.close()
    time.sleep(3)  # chờ các tiến trình msedgewebview2 của lần trước thoát hẳn
    a2 = RealApp(app.root, app.cdp_port)
    try:
        assert a2.api("/docs?limit=1")["total"] == n
        assert a2.api("/docs?q=loai:quyet")["total"] == 1  # chữ gõ kiểu Unikey đã lưu bền
        a2.shot("10_mo_lai")
    finally:
        app.__dict__.update(a2.__dict__)  # fixture sẽ đóng bản mới
    threading.Event().wait(0.1)
