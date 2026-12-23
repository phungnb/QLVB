"""Giao diện tìm nâng cao: mở Lọc thêm, gõ cú pháp, xem vị trí từ khóa, nhảy trang PDF, xuất kết quả."""
import pytest

from helpers import make_docx, make_pdf

pytestmark = pytest.mark.e2e


@pytest.fixture
def kho(app, src):
    make_pdf(src / "bc.pdf", ["Bao cao nghiem thu may CNC", "Ket qua do kiem", "Kien nghi bao tri may CNC"])
    make_docx(src / "hd.docx", ["Số: 12/HĐ-2024", "Hợp đồng gia công thép", "Điều 3: thép tấm SUS304", "Điều 7: thanh toán thép"])
    for n in ("bc.pdf", "hd.docx"):
        app.store.import_file(str(src / n))
    s = app.store
    with s.lock:
        rows = s.q("SELECT d.id, f.orig_name FROM documents d JOIN files f ON f.id=d.current_file_id")
    ids = {r["orig_name"]: r["id"] for r in rows}
    s.update_docs([ids["hd.docx"]], {"doc_type": "Hợp đồng", "signer": "Nguyễn Văn An", "doc_date": "2024-06-30"})
    s.update_docs([ids["bc.pdf"]], {"doc_type": "Báo cáo", "signer": "Lê Văn Cường", "doc_date": "2023-01-05"})
    app.ids = ids
    app.reload_rows()
    return app


def search(app, q):
    app.page.fill("#q", q)
    app.page.wait_for_timeout(700)


def test_cu_phap_hien_chip_va_loc_dung(kho):
    search(kho, 'loai:"hợp đồng" ky:an')
    assert kho.page.locator("#rows tr").count() == 1
    chips = kho.page.locator("#chips").inner_text()
    assert "Loại: hợp đồng" in chips and "Người ký: an" in chips


def test_cu_phap_sai_hien_loi_bang_loi(kho):
    search(kho, "tu:32/13/2024")
    assert "Không hiểu ngày" in kho.page.locator("#chips .err").inner_text()


def test_mo_loc_them_va_loc_theo_ngay(kho):
    kho.page.click("#btnFilter")
    assert kho.page.locator("#adv").is_visible()
    kho.page.fill("#fFrom", "01/01/2024")
    kho.page.keyboard.press("Enter")
    kho.page.wait_for_timeout(500)
    assert kho.page.locator("#rows tr").count() == 1
    assert "Từ ngày: 01/01/2024" in kho.page.locator("#chips").inner_text()
    kho.page.click("#btnClearFilter")
    kho.page.wait_for_timeout(500)
    assert kho.page.locator("#rows tr").count() == 2


def test_loc_dang_tep(kho):
    kho.page.click("#btnFilter")
    kho.page.select_option("#fExt", "pdf")
    kho.page.wait_for_timeout(500)
    assert kho.page.locator("#rows tr").count() == 1


def test_goi_y_trong_o_loai(kho):
    vals = kho.page.eval_on_selector_all("#dlType option", "els => els.map(e => e.value)")
    assert "Hợp đồng" in vals and "Báo cáo" in vals


def test_dong_ket_qua_pdf_ghi_so_trang(kho):
    search(kho, "bao tri")
    assert "Tr. 3" in kho.page.locator("#rows tr .snip").inner_text()


def test_vi_tri_tu_khoa_pdf_bam_nhay_trang(kho):
    search(kho, "may cnc")
    kho.page.click("#rows tr td:nth-child(3)")
    kho.page.wait_for_selector("#hitsSec [data-hit]")
    assert "2 lần" in kho.page.locator("#hitsSec h3").inner_text().lower()
    kho.page.locator("#hitsSec [data-hit]").nth(1).click()
    kho.page.wait_for_timeout(300)
    assert "#page=3" in kho.page.locator("#detail .preview iframe").get_attribute("src")


def test_vi_tri_tu_khoa_word_to_sang_va_cuon(kho):
    search(kho, "thép")
    kho.page.locator("#rows tr", has_text="12/HĐ-2024").locator("td").nth(2).click()
    kho.page.wait_for_selector("#pvText mark")
    assert kho.page.locator("#pvText mark").count() == 3
    kho.page.locator("#hitsSec [data-hit]").nth(2).click()
    assert kho.page.locator("#pvText mark.on").inner_text() == "thép"
    assert kho.page.locator("#pvText mark").nth(2).get_attribute("class") == "on"


def test_tu_khoa_chi_o_thong_tin(kho):
    search(kho, "12/HĐ-2024")
    kho.page.click("#rows tr td:nth-child(3)")
    kho.page.wait_for_timeout(800)
    t = kho.page.locator("#hitsSec").inner_text().lower()
    assert "1 lần" in t  # số ký hiệu cũng có trong nội dung tệp


def test_meo_tim_nhanh(kho):
    kho.page.click("#btnFilter")
    kho.page.click("#btnSyntax")
    assert "loai:" in kho.page.locator("#modal").inner_text()
    kho.page.click("#sxClose")


def test_xuat_ket_qua_ra_excel(kho):
    search(kho, "loai:hop")
    kho.page.click("#btnExportHits")
    assert "Đã xuất 1 văn bản" in kho.toast()


@pytest.fixture
def mo(kho, monkeypatch):
    from qlvb.api.routes import files
    calls = []
    monkeypatch.setattr(files, "open_with_os", lambda p, **kw: calls.append((p, kw)) or {"app": "msedge.exe", "page": bool(kw.get("page"))})
    kho.calls = calls
    return kho


def test_nut_mo_tren_dong_ket_qua_mo_dung_trang(mo):
    search(mo, "bao tri")
    mo.page.click("#rows tr .open-btn")
    mo.page.wait_for_timeout(500)
    p, kw = mo.calls[-1]
    assert p.endswith(".pdf") and kw["page"] == 3 and kw["term"] == "bao tri"
    assert "trang 3" in mo.toast()


def test_bam_vi_tri_tu_khoa_mo_bang_phan_mem_tren_may(mo):
    search(mo, "may cnc")
    mo.page.click("#rows tr td:nth-child(3)")
    mo.page.wait_for_selector("#hitsSec [data-hit]")
    mo.page.locator("#hitsSec [data-hit]").nth(1).click()
    mo.page.wait_for_timeout(500)
    assert mo.calls[-1][1]["page"] == 3


def test_nut_mo_tep_o_chi_tiet_mo_trang_dau_co_tu_khoa(mo):
    search(mo, "bao tri")
    mo.page.click("#rows tr td:nth-child(3)")
    mo.page.wait_for_selector("#hitsSec [data-hit]")
    mo.page.click('#detail [data-a="open"]')
    mo.page.wait_for_timeout(500)
    assert mo.calls[-1][1]["page"] == 3


def test_bam_dup_stt_mo_tep_word_khong_kem_trang(mo):
    mo.page.locator("#rows tr", has_text="12/HĐ-2024").locator("td").nth(1).dblclick()
    mo.page.wait_for_timeout(500)
    p, kw = mo.calls[-1]
    assert p.endswith(".docx") and not kw["page"]


def test_phan_mem_khong_nhay_trang_thi_nhac_so_trang(kho, monkeypatch):
    from qlvb.api.routes import files
    monkeypatch.setattr(files, "open_with_os", lambda p, **kw: {"app": "PDFXEdit.exe", "page": False})
    search(kho, "bao tri")
    kho.page.click("#rows tr .open-btn")
    assert "hãy tới trang 3" in kho.toast()
