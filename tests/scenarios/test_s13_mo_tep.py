"""Nhóm 13 - Mở tệp bằng phần mềm có sẵn trên máy: đúng trang PDF với phần mềm hỗ trợ, an toàn với từ khóa lạ."""
import pytest

from helpers import make_docx, make_pdf
from qlvb.core.shell import page_command

from .kit import assert_no_500

P = r"C:\QLVB_Data\vault\HD\2026-0001_hop dong.pdf"


@pytest.mark.parametrize("exe,expect", [
    (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "#page=3&search=thep"),
    (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "#page=3&search=thep"),
    (r"C:\Users\a\AppData\Local\CocCoc\Browser\Application\coccoc.exe", "#page=3&search=thep"),
    (r"C:\Program Files\Mozilla Firefox\firefox.exe", "#page=3"),
])
def test_trinh_duyet_mo_dung_trang(exe, expect):
    cmd = page_command(exe, P, 3, "thep")
    assert cmd[0] == exe and cmd[1].startswith("file:///") and cmd[1].endswith(expect)
    assert "%20" in cmd[1]  # dấu cách trong đường dẫn được mã hóa


@pytest.mark.parametrize("exe,expect", [
    (r"C:\Program Files\Adobe\Acrobat DC\Acrobat\Acrobat.exe", ["/A", "page=3&search=thep", P]),
    (r"C:\Program Files (x86)\Adobe\Acrobat Reader DC\Reader\AcroRd32.exe", ["/A", "page=3&search=thep", P]),
    (r"C:\Program Files\Foxit Software\Foxit PDF Reader\FoxitPDFReader.exe", ["/A", "page=3", P]),
    (r"C:\Users\a\AppData\Local\SumatraPDF\SumatraPDF.exe", ["-reuse-instance", "-page", "3", "-search", "thep", P]),
])
def test_phan_mem_pdf_mo_dung_trang(exe, expect):
    assert page_command(exe, P, 3, "thep")[1:] == expect


@pytest.mark.parametrize("exe", ["", None, r"C:\Windows\System32\notepad.exe", r"C:\x\PDFXEdit.exe", "winword.exe"])
def test_phan_mem_khac_mo_binh_thuong(exe):
    assert page_command(exe, P, 3, "x") is None


@pytest.mark.parametrize("term,bad", [("a&nameddest=x", "&"), ('a" -x', '"'), ("-silent", "-silent"), ("a#b", "#"),
                                      ("a=b", "="), ("x\x00y", "\x00"), ("a" * 500, "a" * 101)])
def test_tu_khoa_khong_thanh_tham_so_lenh(term, bad):
    for exe in ("Acrobat.exe", "SumatraPDF.exe", "msedge.exe"):
        cmd = page_command(exe, P, 2, term)
        if exe == "Acrobat.exe":
            got = cmd[2].split("search=", 1)[1]
        elif exe == "SumatraPDF.exe":
            got = cmd[cmd.index("-search") + 1]
        else:
            got = cmd[1].split("search=", 1)[1]
        assert bad not in got and not got.startswith("-"), (exe, cmd)


@pytest.fixture
def opened(user, src, monkeypatch):
    calls = []
    from qlvb.api.routes import files
    monkeypatch.setattr(files, "open_with_os", lambda p, **kw: calls.append((p, kw)) or {"app": "msedge.exe", "page": bool(kw.get("page"))})
    make_pdf(src / "bc.pdf", ["mot", "hai", "bao tri may"])
    make_docx(src / "a.docx", ["Văn bản Word"])
    user.import_paths(src)
    user.calls = calls
    return user


def _fid(user, q):
    return user.docs(q=q)["rows"][0]["file_id"]


def test_mo_pdf_dung_trang(opened):
    r = opened.post(f"/files/{_fid(opened, 'bao tri')}/open", {"page": 3, "term": "bao tri"})
    assert r.status_code == 200 and r.json()["page"] is True
    p, kw = opened.calls[-1]
    assert p.endswith(".pdf") and kw == {"page": 3, "term": "bao tri"}


def test_mo_khong_kem_trang(opened):
    r = opened.post(f"/files/{_fid(opened, 'van ban word')}/open")
    assert r.status_code == 200
    assert opened.calls[-1][1] == {"page": None, "term": ""}


def test_mo_than_rong(opened):
    r = opened.post(f"/files/{_fid(opened, 'van ban word')}/open", {})
    assert r.status_code == 200


@pytest.mark.parametrize("body", [{"page": 0}, {"page": -1}, {"page": "x"}, {"page": 10**9}, {"term": "a" * 1000},
                                  {"page": 1.5}, {"page": None, "term": None}, [], "abc"])
def test_mo_tham_so_la(opened, body):
    r = opened.post(f"/files/{_fid(opened, 'bao tri')}/open", body)
    assert_no_500(r)
    assert r.status_code in (200, 422)


def test_mo_ghi_lich_su(opened):
    fid = _fid(opened, "bao tri")
    opened.post(f"/files/{fid}/open", {"page": 2})
    did = opened.docs(q="bao tri")["rows"][0]["id"]
    assert any(h["action"] == "OPEN_EXTERNAL" for h in opened.doc(did)["history"])
