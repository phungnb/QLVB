"""Cây thư mục mẫu: mẫu mặc định, sửa mẫu, tạo/chạy lại, năm, dòng sai, quá sâu."""
import datetime
import os

import pytest

from qlvb.errors import QlvbError
from qlvb.services.folders import DEFAULT_FOLDER_TEMPLATE


def names(store):
    return sorted(f["name"] for f in store.list_folders() if not f["is_pool"])


def test_mau_mac_dinh(store):
    lines = store.get_folder_template()
    assert lines == DEFAULT_FOLDER_TEMPLATE
    assert all("{year}" in x for x in lines)


def test_tao_cay_mac_dinh_va_chay_lai(store):
    r = store.create_folder_tree(2027)
    # 1 thư mục năm + 6 thư mục con
    assert r["created"] == 7 and r["skipped"] == 0
    assert "2027" in names(store) and "01. Đảng ủy" in names(store)
    for f in store.list_folders():
        if not f["is_pool"]:
            assert os.path.isdir(os.path.join(store.vault, *f["rel_dir"].split("/")))
    r2 = store.create_folder_tree(2027)
    assert r2["created"] == 0 and r2["skipped"] == 7
    assert len(names(store)) == 7


def test_nam_khac_tao_cay_rieng(store):
    store.create_folder_tree(2026)
    r = store.create_folder_tree(2027)
    assert r["created"] == 7
    assert "2026" in names(store) and "2027" in names(store)


def test_nam_mac_dinh_la_nam_nay(store):
    r = store.create_folder_tree()
    assert r["year"] == datetime.date.today().year
    assert str(r["year"]) in names(store)


@pytest.mark.parametrize("year", ["abc", "27", "20277", 1800, 2200, "20a7", -2027])
def test_nam_sai(store, year):
    with pytest.raises(QlvbError):
        store.create_folder_tree(year)
    assert names(store) == []


def test_sua_mau_roi_tao(store):
    saved = store.set_folder_template(["{year}/Văn thư", "{year}/Kế toán/Hóa đơn", "Hồ sơ chung"])
    assert store.get_folder_template() == saved
    r = store.create_folder_tree(2027)
    assert r["created"] == 5  # 2027, Văn thư, Kế toán, Hóa đơn, Hồ sơ chung
    assert {"Văn thư", "Kế toán", "Hóa đơn", "Hồ sơ chung"} <= set(names(store))


def test_mau_dang_chu_nhieu_dong(store):
    store.set_folder_template("{year}/Một\n\n# ghi chú\n{year}/Hai\n")
    assert store.get_folder_template() == ["{year}/Một", "{year}/Hai"]


def test_mau_dong_trung_va_khong_dau(store):
    saved = store.set_folder_template(["{year}/Đảng ủy", "{year}/dang uy", "{year}/ĐẢNG ỦY"])
    assert saved == ["{year}/Đảng ủy"]


def test_da_co_thu_muc_khong_dau_thi_bo_qua(store):
    nam = store.create_folder("2027")
    store.create_folder("01. Dang uy", nam)  # viết không dấu từ trước
    r = store.create_folder_tree(2027)
    assert r["skipped"] == 2  # 2027 và 01. Đảng ủy
    assert r["created"] == 5
    assert names(store).count("01. Dang uy") == 1
    assert "01. Đảng ủy" not in names(store)


@pytest.mark.parametrize("lines", [
    [], ["", "   ", "# chỉ ghi chú"], ["{year}//Văn thư"], ["{year}/../Ngoài"], ["{nam}/Văn thư"],
    ["a/b/c/d/e"], ["x" * 101], ["{year}/Văn thư", "a/b/c/d/e"],
])
def test_mau_sai_bi_chan_va_khong_tao_gi(store, lines):
    with pytest.raises(QlvbError):
        store.set_folder_template(lines)
    assert names(store) == []
    assert store.get_folder_template() == DEFAULT_FOLDER_TEMPLATE  # mẫu cũ giữ nguyên


def test_mau_qua_sau_bao_ro(store):
    with pytest.raises(QlvbError) as e:
        store.set_folder_template(["{year}/a/b/c/d"])
    assert "4" in str(e.value)


def test_mau_bon_cap_van_duoc(store):
    store.set_folder_template(["{year}/a/b/c"])
    r = store.create_folder_tree(2027)
    assert r["created"] == 4


def test_mau_dau_gach_nguoc_va_dau_cach(store):
    saved = store.set_folder_template(["  {year}\\Văn thư đến  ", "/{year}/Văn thư đi/"])
    assert saved == ["{year}/Văn thư đến", "{year}/Văn thư đi"]
    store.create_folder_tree(2027)
    assert {"Văn thư đến", "Văn thư đi"} <= set(names(store))


def test_mau_khong_co_year(store):
    store.set_folder_template(["Thư mục cố định/Con"])
    r = store.create_folder_tree(2030)
    assert r["created"] == 2
    assert "2030" not in names(store)
