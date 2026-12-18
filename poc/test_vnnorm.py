import sys, os, unicodedata
sys.path.insert(0, os.path.dirname(__file__))
from vnnorm import norm, nfc, fold

cases = {
    "Quyết định điều động": "quyet dinh dieu dong",
    "ĐƠN VỊ ĐỀ NGHỊ": "don vi de nghi",
    "Hợp đồng gia công 08/HĐ-26": "hop dong gia cong 08/hd-26",
    "Ưu tiên ỨNG DỤNG": "uu tien ung dung",
    "Nghị định 30/2020/NĐ-CP": "nghi dinh 30/2020/nd-cp",
}
ok = True
for src, exp in cases.items():
    for variant in (src, unicodedata.normalize("NFD", src)):  # dán từ nguồn NFD
        got = norm(variant)
        if got != exp:
            ok = False; print("FAIL", repr(variant), got, exp)
    s = nfc(src)
    if len(fold(s)) != len(s):
        ok = False; print("FAIL length", src)
print("vnnorm:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
