import io, sys, tempfile, unittest, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qlvb.core import Vault, extract_text, suggest

MAU = ("ỦY BAN NHÂN DÂN XÃ\nSố: 125/TB-UBND\nThông báo\n"
       "V/v báo cáo công tác đảng năm 2026\nNgày 20/12/2026\n"
       "Đề nghị các đơn vị gửi báo cáo trước ngày 25/12/2026.")


def docx_bytes(text):
    xml = ('<?xml version="1.0"?><w:document xmlns:w="urn:x"><w:body>'
           f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


class TestQLVB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.v = Vault(Path(self.tmp.name) / "kho")

    def tearDown(self):
        self.v.db.close()
        self.tmp.cleanup()

    def test_suggest(self):
        s = suggest("scan001.txt", MAU)
        self.assertEqual(s["loai"], "Thông báo")
        self.assertEqual(s["so_hieu"], "125/TB-UBND")
        self.assertEqual(s["ngay"], "2026-12-20")
        self.assertEqual(s["han"], "2026-12-25")
        self.assertIn("125-TB-UBND", s["ten_goi_y"])

    def test_docx_extract(self):
        self.assertIn("Báo cáo", extract_text("a.docx", docx_bytes("Báo cáo tháng")))

    def test_ingest_search_khong_dau_va_trung(self):
        r = self.v.ingest("scan001.txt", MAU.encode())
        self.assertFalse(r["trung"])
        self.assertTrue((self.v.root / r["duong_dan"]).exists())
        self.assertTrue(self.v.ingest("khac.txt", MAU.encode())["trung"])
        hits = self.v.search("bao cao cong tac dang")
        self.assertEqual(len(hits), 1)
        self.assertIn("báo cáo", self.v.preview(hits[0]["id"])["noi_dung"])

    def test_tree_so_va_han(self):
        made = self.v.create_tree(2026)
        self.assertEqual(len(made), 9)
        a = self.v.add_register("den", "125/TB-UBND", "Báo cáo", "UBND xã",
                                ngay="2026-12-20", han="2026-12-25")
        b = self.v.add_register("den", ngay="2026-12-21", han="2026-12-26")
        self.assertEqual((a["so"], b["so"]), (1, 2))
        t = self.v.tasks(today="2026-12-26")
        self.assertEqual(len(t["qua_han"]), 1)
        self.assertEqual(len(t["hom_nay"]), 1)

    def test_backup(self):
        self.v.ingest("a.txt", MAU.encode())
        p = self.v.backup()
        with zipfile.ZipFile(p) as z:
            self.assertIn("MANIFEST.json", z.namelist())
            self.assertIn("qlvb.db", z.namelist())


if __name__ == "__main__":
    unittest.main()
