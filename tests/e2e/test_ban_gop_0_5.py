"""Bản gộp 0.5.0: mọi hộp thoại mới mở được trên cùng một giao diện, không lỗi JavaScript.
Các nhánh A-H được thử riêng; ở đây kiểm chúng không giẫm lên nhau khi chạy chung."""
import pytest

from helpers import make_docx

pytestmark = pytest.mark.e2e


def _menu(app, act):
    app.page.click("#btnMore")
    app.page.click(f'[data-act="{act}"]')
    app.page.wait_for_selector(".modal", state="visible")


def _close(app):
    app.page.evaluate("closeModal()")
    app.page.wait_for_timeout(150)


@pytest.mark.parametrize("act, chu", [
    ("pool", "Bể chứa tự phân loại"),
    ("tree", "cây thư mục"),
    ("restore", "Khôi phục từ sao lưu"),
    ("audit", "Nhật ký thao tác"),
])
def test_mo_hop_thoai_moi(app, act, chu):
    _menu(app, act)
    assert chu.lower() in app.page.locator(".modal").inner_text().lower()
    _close(app)


def test_chi_tiet_co_do_mat_va_han_xu_ly_va_hoan_tac(app, src):
    make_docx(src / "cv.docx", ["Số: 05/CV", "Đề nghị báo cáo trước ngày 15/01/2027"])
    did = app.store.import_file(str(src / "cv.docx"))["document_id"]
    app.reload_rows()
    app.page.click(f'#rows tr[data-id="{did}"] td:nth-child(3)')
    det = app.page.locator('[data-k="secrecy"]')
    det.wait_for(state="attached")
    assert app.page.locator('[data-k="due_date"]').count() == 1
    assert app.page.locator('[data-k="task_status"]').count() == 1
    # đổi độ mật trên giao diện rồi hoàn tác bằng nút
    det.select_option("MAT")
    app.page.wait_for_timeout(400)
    assert app.store.get_doc(did)["secrecy"] == "MAT"
    app.page.wait_for_function("!document.querySelector('#btnUndo').disabled")
    app.page.click("#btnUndo")
    app.page.wait_for_timeout(500)
    assert app.store.get_doc(did)["secrecy"] == ""
