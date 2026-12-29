"""Nhóm 14 - Bể chứa tự phân loại: thả cả loạt, gợi ý kèm lý do, lưu tất cả, hoàn tác đợt vào Thùng rác."""
import os
import shutil

import pytest

from .kit import H, assert_no_500


def txt(src, name, body):
    p = src / name
    p.write_text(body, encoding="utf-8")
    return str(p)


def plan(user, paths):
    r = user.post("/pool/plan", {"paths": paths})
    assert r.status_code == 200, r.text
    return r.json()


def save_items(p):
    return [{"path": it["path"], "folder_id": it["folder_id"], "doc_type": it["classify"]["loai"]}
            for it in p["items"] if it["result"] == "VALID"]


def test_50_tep_lan_trung_luu_tat_ca_roi_hoan_tac(user, src):
    """Nghiệm thu A: 50 tệp lẫn trùng báo đúng số, lưu rồi hoàn tác kho về như cũ, tệp trong Thùng rác."""
    user.new_folder("Đảng ủy")
    paths = [txt(src, f"bc{i}.txt", f"Báo cáo chi bộ tháng {i}") for i in range(40)]
    for i in range(10):  # 10 bản sao trùng nội dung
        dup = str(src / f"sao{i}.txt")
        shutil.copy(paths[i], dup)
        paths.append(dup)
    p = plan(user, paths)
    assert p["counts"]["valid"] == 40 and p["counts"]["duplicate"] == 10 and p["counts"]["error"] == 0
    assert user.state()["stats"]["total"] == 0  # xem trước chưa lưu gì
    r = user.post("/pool/save-all", {"items": save_items(p)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["counts"]["added"] == 40 and len(body["doc_ids"]) == 40
    assert user.state()["stats"]["total"] == 40
    undo = user.post("/pool/undo", {"doc_ids": body["doc_ids"]}).json()
    assert undo["trashed"] == 40 and not undo["errors"]
    st = user.state()["stats"]
    assert st["total"] == 0 and st["trash"] == 40
    assert user.docs(trash=True)["total"] == 40


@pytest.mark.parametrize("body,nganh,loai", [
    ("BÁO CÁO sinh hoạt chi bộ", "Đảng ủy", "Báo cáo"),
    ("Bao cao chi bo khong dau", "Đảng ủy", "Báo cáo"),
    ("THÔNG BÁO của Ủy ban nhân dân xã về lịch họp", "Chính quyền", "Thông báo"),
    ("Kế hoạch tuyên truyền năm 2027", "Tuyên huấn", "Kế hoạch"),
    ("Biên bản họp hội phụ nữ", "Đoàn thể", "Biên bản"),
    ("Nội dung lạ không từ khóa", "", ""),
])
def test_goi_y_nganh_loai_kem_ly_do(user, src, body, nganh, loai):
    p = plan(user, [txt(src, "x.txt", body)])
    it = p["items"][0]
    assert it["classify"]["nganh"] == nganh and it["classify"]["loai"] == loai
    if nganh:
        assert "thấy từ khóa" in it["reason"]


def test_goi_y_thu_muc_theo_ten_nganh_va_loai(user, src):
    dang = user.new_folder("Đảng ủy").json()["id"]
    user.new_folder("Báo cáo")
    p = plan(user, [txt(src, "a.txt", "Báo cáo chi bộ")])
    assert p["items"][0]["folder_id"] == dang  # ngành ưu tiên hơn loại


def test_khong_ro_thu_muc_thi_ve_be_chua(user, src):
    p = plan(user, [txt(src, "a.txt", "Nội dung lạ")])
    assert p["items"][0]["folder_id"] == user.state()["pool_id"]
    assert "Bể chứa" in p["items"][0]["reason"]


def test_quy_tac_dinh_tuyen_thang_goi_y_tu_khoa(user, src):
    user.new_folder("Đảng ủy")
    khac = user.new_folder("Hồ sơ khác").json()["id"]
    user.post("/rules", {"folder_id": khac, "kind": "KEYWORD", "pattern": "chi bộ"})
    p = plan(user, [txt(src, "a.txt", "Báo cáo chi bộ")])
    assert p["items"][0]["folder_id"] == khac and "quy tắc" in p["items"][0]["reason"]


def test_sua_thu_muc_tung_dong_khi_luu(user, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ 1")
    b = txt(src, "b.txt", "Báo cáo chi bộ 2")
    f1 = user.new_folder("Thư mục một").json()["id"]
    f2 = user.new_folder("Thư mục hai").json()["id"]
    r = user.post("/pool/save-all", {"items": [{"path": a, "folder_id": f1}, {"path": b, "folder_id": f2}]})
    ids = r.json()["doc_ids"]
    assert [user.doc(i)["folder_id"] for i in ids] == [f1, f2]


def test_trung_voi_kho_va_trong_thung_rac(user, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ")
    doc = user.post("/pool/save-all", {"items": [{"path": a}]}).json()["doc_ids"][0]
    p = plan(user, [a])
    assert p["items"][0]["result"] == "DUPLICATE" and "Đã có trong kho" in p["items"][0]["reason"]
    user.post("/pool/undo", {"doc_ids": [doc]})
    p2 = plan(user, [a])
    assert p2["items"][0]["in_trash"] is True and "Thùng rác" in p2["items"][0]["reason"]


@pytest.mark.parametrize("paths,loi,rac", [
    ([], None, None),                                   # để trống: báo lỗi 400
    ([""], 1, 0),                                       # đường dẫn trống
    (["/khong/co/tep-nay.txt"], 1, 0),                  # tệp không tồn tại
])
def test_plan_nhap_sai(user, paths, loi, rac):
    r = user.post("/pool/plan", {"paths": paths})
    assert_no_500(r)
    if loi is None:
        assert r.status_code == 400
    else:
        assert r.json()["counts"]["error"] == loi and r.json()["counts"]["junk"] == rac


def test_plan_tep_rac_va_thu_muc(user, src):
    junk = txt(src, "~$bao-cao.txt", "x")
    p = plan(user, [junk, str(src)])
    assert p["counts"]["junk"] == 1 and p["counts"]["error"] == 1 and p["counts"]["valid"] == 0


def test_luu_tat_ca_trung_tu_bo(user, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ")
    b = str(src / "b.txt"); shutil.copy(a, b)
    r = user.post("/pool/save-all", {"items": [{"path": a}, {"path": b}]})
    assert r.json()["counts"] == {"added": 1, "duplicate": 1, "error": 0, "junk": 0}


def test_luu_thu_muc_khong_ton_tai_chi_loi_dong_do(user, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ 1")
    b = txt(src, "b.txt", "Báo cáo chi bộ 2")
    r = user.post("/pool/save-all", {"items": [{"path": a, "folder_id": 9999}, {"path": b}]})
    assert_no_500(r)
    assert r.json()["counts"]["added"] == 1 and r.json()["counts"]["error"] == 1


@pytest.mark.parametrize("url,body", [
    ("/pool/save-all", {"items": []}),
    ("/pool/save-all", {"items": [{"path": ""}]}),
    ("/pool/undo", {"doc_ids": []}),
    ("/pool/plan", {"paths": "không phải danh sách"}),
    ("/pool/save-all", {"items": [{"folder_id": 1}]}),
])
def test_api_nhap_sai_khong_500(user, url, body):
    r = user.post(url, body)
    assert_no_500(r)
    assert r.status_code >= 400 or r.json()["counts"]["error"] == 1


def test_hoan_tac_khong_xoa_han_tep(user, src, store):
    a = txt(src, "a.txt", "Báo cáo chi bộ")
    doc = user.post("/pool/save-all", {"items": [{"path": a}]}).json()["doc_ids"][0]
    user.post("/pool/undo", {"doc_ids": [doc]})
    f = store.q1("SELECT * FROM files WHERE document_id=?", (doc,))
    assert ".trash" in f["rel_path"] and os.path.isfile(store.abs_path(f))
    # khôi phục lại được như văn bản thùng rác thường
    assert user.post("/docs/restore", {"ids": [doc]}).status_code == 200
    assert user.state()["stats"]["total"] == 1


def test_hoan_tac_ma_sai_va_lan_hai(user, src):
    a = txt(src, "a.txt", "Báo cáo chi bộ")
    doc = user.post("/pool/save-all", {"items": [{"path": a}]}).json()["doc_ids"][0]
    r = user.post("/pool/undo", {"doc_ids": [9999, doc]}).json()
    assert r["trashed"] == 1 and len(r["errors"]) == 1
    r2 = user.post("/pool/undo", {"doc_ids": [doc]}).json()
    assert r2["trashed"] == 0 and r2["skipped"] == 1


def test_tu_khoa_sua_duoc_qua_api(user, src):
    s = user.get("/pool/settings").json()
    assert any(x["name"] == "Đảng ủy" for x in s["nganh"])
    s["nganh"] = [{"name": "Phòng họp", "keywords": ["phòng họp số 9"]}]
    r = user.c.put("/api/pool/settings", headers=H, json=s)  # kit chưa có put()
    assert r.status_code == 200, r.text
    p = plan(user, [txt(src, "a.txt", "Hop tai phong hop so 9, bao cao thang")])
    assert p["items"][0]["classify"]["nganh"] == "Phòng họp"


@pytest.mark.parametrize("bad", [
    {"nganh": [{"name": "", "keywords": ["x"]}], "cap_gui": [], "loai": []},
    {"nganh": [{"name": "A", "keywords": []}], "cap_gui": [], "loai": []},
    {"nhom_la": []},
])
def test_tu_khoa_sai_bi_chan(user, bad):
    r = user.c.put("/api/pool/settings", headers=H, json=bad)
    assert_no_500(r)
    assert r.status_code == 400


def test_loai_van_ban_duoc_luu_theo_goi_y(user, src):
    p = plan(user, [txt(src, "a.txt", "BÁO CÁO chi bộ tháng 5")])
    doc = user.post("/pool/save-all", {"items": save_items(p)}).json()["doc_ids"][0]
    assert user.doc(doc)["doc_type"] == "Báo cáo"
