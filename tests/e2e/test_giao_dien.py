"""Nhóm 12 - Giao diện: người dùng không rành máy tính bấm, gõ, bấm đúp, bấm Esc, thu nhỏ cửa sổ."""
import pytest

from helpers import make_docx

pytestmark = pytest.mark.e2e


@pytest.fixture
def co_van_ban(app, src):
    for i, (num, summ) in enumerate([("125/QĐ-CTY", "Về việc điều động cán bộ"), ("12/HĐ-2026", "Hợp đồng gia công khung")]):
        make_docx(src / f"{i}.docx", [f"Số: {num}", summ])
        app.store.import_file(str(src / f"{i}.docx"))
    app.reload_rows()
    return app


def test_mo_trang_khong_loi(app):
    assert app.page.title()
    assert app.page.locator("#title").inner_text() == "Tất cả văn bản"


def test_sai_token_bao_ro(app):
    app.page.goto(app.url.replace("e2etoken", "sai"))
    app.page.reload()
    app.page.wait_for_timeout(600)
    assert "Phiên làm việc" in app.toast()
    app.errors.clear()  # lỗi 401 trong console là đúng mong đợi


def test_tai_lai_trang_giu_phien(co_van_ban):
    co_van_ban.page.reload()
    co_van_ban.page.wait_for_timeout(600)
    assert co_van_ban.page.locator("#rows tr").count() == 2


def test_tao_thu_muc_bang_enter(app):
    app.page.click("#btnNewFolder")
    app.page.fill("#pt", "Hợp đồng")
    app.page.keyboard.press("Enter")
    app.page.wait_for_timeout(500)
    assert "Hợp đồng" in app.page.locator("#tree").inner_text()


def test_tao_thu_muc_bam_enter_hai_lan(app):
    app.page.click("#btnNewFolder")
    app.page.fill("#pt", "Công văn")
    app.page.keyboard.press("Enter")
    app.page.keyboard.press("Enter")
    app.page.wait_for_timeout(600)
    assert app.page.locator("#tree .tree-row").count() == 1


def test_tao_thu_muc_trung_ten_bao_loi(app):
    for _ in range(2):
        app.page.click("#btnNewFolder")
        app.page.fill("#pt", "Quyết định")
        app.page.click("#po")
        app.page.wait_for_timeout(400)
    assert "Đã có thư mục" in app.toast()
    app.errors.clear()


def test_esc_dong_hop_thoai(app):
    app.page.click("#btnNewFolder")
    app.page.keyboard.press("Escape")
    app.page.wait_for_timeout(200)
    assert app.page.locator("#modal").is_hidden()


def test_tai_tep_len(app, src):
    p = src / "tai_len.docx"
    make_docx(p, ["Công văn tải lên từ trình duyệt"])
    app.page.set_input_files("#uploadInput", str(p))
    app.page.wait_for_timeout(2500)
    app.reload_rows()
    assert app.page.locator("#rows tr").count() == 1


def test_sua_trich_yeu_tai_cho(co_van_ban):
    pg = co_van_ban.page
    pg.click("#rows tr:nth-child(1) td[data-f=summary]")  # lần 1: chọn dòng
    pg.click("#rows tr:nth-child(1) td[data-f=summary]")  # lần 2: sửa
    pg.wait_for_timeout(200)
    pg.keyboard.press("Control+A")
    pg.keyboard.type("Trích yếu đã sửa")
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(500)
    assert co_van_ban.store.list_docs(q="trich yeu da sua")["total"] == 1


def test_esc_huy_sua(co_van_ban):
    pg = co_van_ban.page
    before = pg.locator("#rows tr:nth-child(1) td[data-f=summary]").inner_text()
    pg.dblclick("#rows tr:nth-child(1) td[data-f=summary]")
    pg.keyboard.press("Control+A")
    pg.keyboard.type("không lưu cái này")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(300)
    assert pg.locator("#rows tr:nth-child(1) td[data-f=summary]").inner_text() == before


@pytest.mark.parametrize("typed,shown", [("5/3/26", "05/03/2026"), ("05.03.2026", "05/03/2026"), ("2026-03-05", "05/03/2026")])
def test_go_ngay_trong_bang(co_van_ban, typed, shown):
    pg = co_van_ban.page
    pg.dblclick("#rows tr:nth-child(1) td[data-f=doc_date]")
    pg.keyboard.press("Control+A")
    pg.keyboard.type(typed)
    pg.keyboard.press("Enter")
    pg.wait_for_timeout(500)
    co_van_ban.reload_rows()
    assert shown in pg.locator("#rows").inner_text()


def test_go_ngay_khong_co_that(co_van_ban):
    pg = co_van_ban.page
    pg.dblclick("#rows tr:nth-child(1) td[data-f=doc_date]")
    pg.keyboard.press("Control+A")
    pg.keyboard.type("31/02/2026")
    pg.keyboard.press("Enter")
    assert "không có thật" in co_van_ban.toast()
    assert co_van_ban.store.q1("SELECT count(*) AS n FROM documents WHERE doc_date='2026-02-31'")["n"] == 0


def test_tim_khong_dau(co_van_ban):
    pg = co_van_ban.page
    pg.fill("#q", "dieu dong")
    pg.wait_for_timeout(800)
    assert pg.locator("#rows tr").count() == 1
    pg.fill("#q", "")
    pg.wait_for_timeout(800)
    assert pg.locator("#rows tr").count() == 2


@pytest.mark.parametrize("q", ['"(', "*", "OR", "'; DROP", "🔥", "a" * 300])
def test_tim_ky_tu_la_khong_bao_loi(co_van_ban, q):
    pg = co_van_ban.page
    pg.fill("#q", q)
    pg.wait_for_timeout(700)
    assert pg.locator("#toast").is_hidden() or "Lỗi" not in pg.locator("#toast").inner_text()


def test_chon_nhieu_va_chuyen_thu_muc(co_van_ban):
    pg = co_van_ban.page
    fid = co_van_ban.store.create_folder("Lưu trữ")
    co_van_ban.reload_rows()
    pg.check("#chkAll")
    pg.wait_for_timeout(200)
    assert pg.locator("#batch").is_visible()
    pg.select_option("#bMove", str(fid))
    pg.wait_for_timeout(300)
    pg.click("#mo")
    pg.wait_for_timeout(600)
    assert co_van_ban.store.list_docs(folder_id=fid)["total"] == 2


def test_xoa_roi_khoi_phuc(co_van_ban):
    pg = co_van_ban.page
    pg.locator("#rows tr:nth-child(1) input[type=checkbox]").check()
    pg.click("#bTrash")
    pg.wait_for_timeout(300)
    if pg.locator("#modal").is_visible():
        pg.click("#po")
    pg.wait_for_timeout(500)
    assert co_van_ban.store.list_docs()["total"] == 1
    pg.click("#navTrash")
    pg.wait_for_timeout(400)
    pg.locator("#rows tr:nth-child(1) input[type=checkbox]").check()
    pg.click("#bRestore")
    pg.wait_for_timeout(500)
    assert co_van_ban.store.list_docs()["total"] == 2


def test_chu_html_khong_chay(co_van_ban):
    did = co_van_ban.store.list_docs()["rows"][0]["id"]
    co_van_ban.store.update_docs([did], {"summary": '<img src=x onerror="alert(1)">'})
    co_van_ban.reload_rows()
    assert '<img src=x' in co_van_ban.page.locator("#rows").inner_text()


def test_canh_bao_trung_so(co_van_ban):
    ids = [r["id"] for r in co_van_ban.store.list_docs()["rows"]]
    co_van_ban.store.update_docs(ids, {"doc_number": "01/TB"})
    co_van_ban.reload_rows()
    co_van_ban.page.click("#rows tr:nth-child(1) td:nth-child(5)")
    co_van_ban.page.wait_for_timeout(600)
    assert co_van_ban.page.locator("#sameNum").is_visible()


def test_man_hinh_nho_khong_tran(co_van_ban):
    pg = co_van_ban.page
    pg.set_viewport_size({"width": 1024, "height": 640})
    pg.wait_for_timeout(300)
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_quy_tac_regex_nguy_hiem_bao_loi(co_van_ban):
    pg = co_van_ban.page
    co_van_ban.store.create_folder("Hợp đồng")
    co_van_ban.reload_rows()
    pg.click("#btnMore")
    pg.click("[data-act=rules]")
    pg.wait_for_timeout(300)
    pg.select_option("#rk", "REGEX")
    pg.fill("#rp", "(a+)+$")
    pg.click("#ra")
    assert "treo" in co_van_ban.toast()
    co_van_ban.errors.clear()


def test_muc_sap_het_hieu_luc(co_van_ban):
    import datetime
    did = co_van_ban.store.list_docs()["rows"][0]["id"]
    co_van_ban.store.update_docs([did], {"expiry_date": (datetime.date.today() + datetime.timedelta(days=5)).isoformat()})
    co_van_ban.reload_rows()
    pg = co_van_ban.page
    assert pg.locator("#navExp").is_visible()
    pg.click("#navExp")
    pg.wait_for_timeout(400)
    assert pg.locator("#rows tr").count() == 1


def test_xuat_so(co_van_ban):
    pg = co_van_ban.page
    pg.click("#btnMore")
    pg.click("[data-act=export]")
    t = co_van_ban.toast()
    assert ".xlsx" in t or "Đã xuất" in t


def test_bam_nhanh_cac_muc(co_van_ban):
    """Bấm liên tục giữa các mục bên trái (người dùng sốt ruột): không lỗi, màn hình cuối đúng mục cuối."""
    pg = co_van_ban.page
    for sel in ["#navPool", "#navTrash", "#navPool", ".brand", "#navTrash", "#navPool"] * 3:
        pg.click(sel)
    pg.wait_for_timeout(800)
    assert pg.locator("#title").inner_text() == "Bể chứa"
