import tempfile, unittest
from pathlib import Path
from qlvb.core import Vault

MAU = [
 ("1.txt", "ĐẢNG ỦY XÃ\nNghị quyết số 12/NQ-ĐU ngày 20/12/2026\nV/v lãnh đạo nhiệm vụ năm 2027, chi bộ triển khai trước ngày 15/01/2027"),
 ("2.txt", "BAN TUYÊN HUẤN\nKế hoạch số 05/KH-TH ngày 21/12/2026\nV/v tuyên truyền giáo dục chính trị quý I"),
 ("3.txt", "ỦY BAN NHÂN DÂN HUYỆN\nCông văn số 88/CV-UBND ngày 22/12/2026\nV/v dân vận khéo, kết nghĩa với nhân dân"),
 ("4.txt", "BAN CHÍNH SÁCH\nBáo cáo số 31/BC-CS ngày 22/12/2026\nV/v thăm thương binh, gia đình liệt sĩ dịp Tết"),
 ("5.txt", "ỦY BAN KIỂM TRA\nThông báo số 09/TB-UBKT ngày 23/12/2026\nV/v kiểm tra giám sát kỷ luật đảng viên"),
 ("6.txt", "ĐOÀN THANH NIÊN\nKế hoạch số 14/KH-ĐTN ngày 24/12/2026\nV/v hoạt động quần chúng, hội phụ nữ phối hợp"),
 ("7.txt", "QUÂN KHU\nChỉ thị số 02/CT-QK ngày 25/12/2026\nV/v bảo vệ an ninh, bảo mật tài liệu"),
]
MAU.append(("8-trung.txt", MAU[0][1]))  # bản trùng của tệp 1


class TestBeChua(unittest.TestCase):
    def test_thay_ca_loat_tu_phan_loai(self):
        with tempfile.TemporaryDirectory() as td:
            v = Vault(Path(td) / "kho")
            items = [(n, t.encode()) for n, t in MAU]
            phan = v.classify_batch(items)
            self.assertEqual([c["trang_thai"] for c in phan].count("sẵn sàng"), 7)
            self.assertIn("trùng", phan[-1]["trang_thai"])
            self.assertTrue(all(c["ly_do"] for c in phan))
            self.assertIn("01. Đảng ủy", phan[0]["thu_muc"])
            self.assertIn("Cấp xã", phan[0]["thu_muc"])       # Đảng ủy xã
            self.assertIn("Cấp trên", phan[6]["thu_muc"])     # Quân khu
            k = v.ingest_batch(items)
            self.assertEqual((k["tong"], k["da_luu"], k["bi_loai"]), (8, 7, 1))
            self.assertEqual(len(v.register("den")), 7)        # tự vào sổ
            self.assertEqual(len(v.search("nghi quyet lanh dao")), 1)
            for c in k["chi_tiet"]:
                if c["da_luu"]:
                    self.assertTrue((v.root / c["duong_dan"]).exists())
            u = v.undo_batch(k["dot"])                          # hoàn tác cả đợt
            self.assertEqual(u, {"ok": True, "da_hoan_tac": 7})
            self.assertEqual(v.register("den"), [])
            self.assertEqual(v.search("nghi quyet"), [])


if __name__ == "__main__":
    unittest.main()
