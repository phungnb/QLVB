"""Unit: bể chứa tự phân loại (phân loại, bộ từ khóa, xem trước, lưu tất cả, hoàn tác đợt)."""
import os
import shutil

import pytest

from qlvb.errors import QlvbError
from qlvb.services.pool import DEFAULT_SETTINGS, classify_text


def txt(src, name, body):
    p = src / name
    p.write_text(body, encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("name,body,nganh,cap,loai", [
    ("a.txt", "BÁO CÁO sinh hoạt chi bộ tháng 5", "Đảng ủy", "", "Báo cáo"),
    ("b.txt", "Bao cao chi bo thang 5", "Đảng ủy", "", "Báo cáo"),          # không dấu vẫn khớp
    ("thong-bao-hop-chi-bo.txt", "Nội dung họp thường kỳ", "Đảng ủy", "", "Thông báo"),  # từ tên tệp
    ("c.txt", "QUYẾT ĐỊNH của Ủy ban nhân dân xã về việc phê duyệt", "Chính quyền", "Xã", "Quyết định"),
    ("d.txt", "CÔNG VĂN của Ủy ban nhân dân huyện về báo cáo", "Chính quyền", "Huyện", "Công văn"),
    ("e.txt", "CHỈ THỊ của Tỉnh ủy về tăng cường lãnh đạo", "", "Cấp trên", "Chỉ thị"),
    ("f.txt", "KẾ HOẠCH tuyên truyền, ban tuyên giáo chủ trì", "Tuyên huấn", "", "Kế hoạch"),
    ("g.txt", "Nội dung không có từ khóa nào đặc biệt", "", "", ""),
    ("h.txt", "chi bộx không phải từ khóa", "", "", ""),                    # khớp nguyên cụm
    ("", "", "", "", ""),                                                    # để trống
])
def test_classify_mac_dinh(name, body, nganh, cap, loai):
    r = classify_text(name, body, DEFAULT_SETTINGS)
    assert (r["nganh"], r["cap_gui"], r["loai"]) == (nganh, cap, loai)
    if nganh:
        assert any("thấy từ khóa" in x for x in r["reasons"])


def test_classify_chon_nhieu_tu_khoa_nhat():
    r = classify_text("x.txt", "Đảng ủy xã họp chi bộ, đảng viên dự", DEFAULT_SETTINGS)
    assert r["nganh"] == "Đảng ủy" and len(r["nganh_keywords"]) >= 3


def test_settings_mac_dinh_va_sua(store):
    s = store.pool_settings()
    assert s["nganh"] and s["cap_gui"] and s["loai"]
    s["nganh"] = [{"name": "Phòng họp", "keywords": ["phòng họp số 9", "  PHÒNG HỌP SỐ 9 "]}]
    saved = store.set_pool_settings(s)
    assert saved["nganh"][0]["keywords"] == ["phòng họp số 9"]  # trùng không dấu bị loại
    assert store.pool_settings()["nganh"][0]["name"] == "Phòng họp"
    assert classify_text("x.txt", "Hop tai phong hop so 9", store.pool_settings())["nganh"] == "Phòng họp"


@pytest.mark.parametrize("bad", [
    None, [], {"nganh": "sai"}, {"la": []},
    {"nganh": [{"name": "", "keywords": ["x"]}]},
    {"nganh": [{"name": "A", "keywords": []}]},
    {"nganh": [{"name": "A", "keywords": ["", "  "]}]},
    {"nganh": [{"name": "A", "keywords": ["x"]}, {"name": "a", "keywords": ["y"]}]},
    {"loai": [{"name": "A", "keywords": "x"}]},
])
def test_settings_sai_bi_chan(store, bad):
    with pytest.raises(QlvbError):
        store.set_pool_settings(bad)


def test_settings_rong_duoc_phep(store):
    store.set_pool_settings({"nganh": [], "cap_gui": [], "loai": []})
    assert classify_text("a.txt", "Báo cáo chi bộ", store.pool_settings())["nganh"] == ""


def test_plan_khong_ghi_vao_kho(store, src):
    fid = store.create_folder("Đảng ủy")
    p = txt(src, "bc.txt", "Báo cáo chi bộ tháng 5")
    plan = store.pool_plan([p])
    assert plan["counts"] == {"valid": 1, "duplicate": 0, "error": 0, "junk": 0, "total": 1}
    it = plan["items"][0]
    assert it["folder_id"] == fid and it["classify"]["nganh"] == "Đảng ủy"
    assert "chi bộ" in it["reason"]
    assert store.stats()["total"] == 0  # xem trước không ghi gì


def test_plan_trung_trong_dot_va_trong_kho(store, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ")
    b = str(src / "b.txt"); shutil.copy(a, b)
    plan = store.pool_plan([a, b])
    assert plan["counts"]["valid"] == 1 and plan["counts"]["duplicate"] == 1
    store.pool_save_all([{"path": a, "folder_id": store.pool_id}])
    plan2 = store.pool_plan([b])
    assert plan2["items"][0]["result"] == "DUPLICATE" and "Đã có trong kho" in plan2["items"][0]["reason"]


def test_plan_loi_rac_trong(store, src):
    junk = txt(src, "~$bao-cao.txt", "x")
    plan = store.pool_plan(["", str(src / "khong-co.txt"), junk, str(src)])
    assert plan["counts"]["error"] == 3 and plan["counts"]["junk"] == 1 and plan["counts"]["valid"] == 0
    with pytest.raises(QlvbError):
        store.pool_plan([])
    with pytest.raises(QlvbError):
        store.pool_plan(None)


def test_plan_quy_tac_dinh_tuyen_uu_tien(store, src):
    dang = store.create_folder("Đảng ủy")
    khac = store.create_folder("Hồ sơ khác")
    store.add_rule(khac, "KEYWORD", "chi bộ")
    plan = store.pool_plan([txt(src, "a.txt", "Báo cáo chi bộ")])
    assert plan["items"][0]["folder_id"] == khac and "quy tắc" in plan["items"][0]["reason"]
    assert dang != khac


def test_save_all_va_hoan_tac_vao_thung_rac(store, src):
    fid = store.create_folder("Đảng ủy")
    paths = [txt(src, f"f{i}.txt", f"Báo cáo chi bộ số {i}") for i in range(5)]
    r = store.pool_save_all([{"path": p, "folder_id": fid, "doc_type": "Báo cáo"} for p in paths])
    assert r["counts"]["added"] == 5 and len(r["doc_ids"]) == 5
    assert all(store.get_doc(i)["folder_id"] == fid and store.get_doc(i)["doc_type"] == "Báo cáo"
               for i in r["doc_ids"])
    undo = store.pool_undo(r["doc_ids"])
    assert undo["trashed"] == 5 and not undo["errors"]
    assert store.stats()["total"] == 0 and store.stats()["trash"] == 5
    for i in r["doc_ids"]:  # tệp vẫn còn trên đĩa trong Thùng rác, không xóa hẳn
        f = store.q1("SELECT * FROM files WHERE document_id=?", (i,))
        assert ".trash" in f["rel_path"] and os.path.isfile(store.abs_path(f))
    assert store.pool_undo(r["doc_ids"])["skipped"] == 5  # hoàn tác lần nữa không lỗi
    actions = [x["action"] for x in store.q("SELECT action FROM audit_logs")]
    assert "POOL_SAVE_ALL" in actions and "POOL_UNDO" in actions


def test_save_all_ton_trong_chon_be_chua(store, src):
    khac = store.create_folder("Hồ sơ khác")
    store.add_rule(khac, "KEYWORD", "chi bộ")
    p = txt(src, "a.txt", "Báo cáo chi bộ")
    r = store.pool_save_all([{"path": p, "folder_id": store.pool_id}])
    assert store.get_doc(r["doc_ids"][0])["folder_id"] == store.pool_id  # không bị quy tắc kéo đi


def test_save_all_loi_tung_dong(store, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ 1")
    b = txt(src, "b.txt", "Báo cáo chi bộ 2")
    r = store.pool_save_all([{"path": a, "folder_id": 9999}, {"path": b, "folder_id": store.pool_id},
                             {"path": ""}, {"path": str(src / "mat.txt")}])
    assert r["counts"] == {"added": 1, "duplicate": 0, "error": 3, "junk": 0}
    with pytest.raises(QlvbError):
        store.pool_save_all([])


def test_undo_ma_sai_van_hoan_tac_duoc_phan_dung(store, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ")
    doc = store.pool_save_all([{"path": a}])["doc_ids"][0]
    r = store.pool_undo([9999, "sai", doc, doc])
    assert r["trashed"] == 1 and len(r["errors"]) == 2
    with pytest.raises(QlvbError):
        store.pool_undo([])
