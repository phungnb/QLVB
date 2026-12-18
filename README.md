# QLVB — Quản lý văn bản chạy local

Phần mềm quản lý văn bản cho văn phòng nhỏ, chạy hoàn toàn trên máy Windows, dạng Portable.

- Lõi: Python, SQLite (WAL + FTS5), FastAPI chỉ nghe 127.0.0.1 kèm token phiên.
- Giao diện: HTML/JS trong cửa sổ pywebview (Edge WebView2), bố cục 3 cột.
- OCR: Tesseract + gói tiếng Việt, chạy nền.
- Bản build: GitHub Actions `Build Windows Portable` → Releases → `QLVB-portable-win64.zip`.

Chạy khi phát triển:
```
pip install -r requirements.txt
python run_qlvb.py --browser --root ./QLVB_Data
python -m pytest -q tests
```

Thư mục: `qlvb/` mã nguồn, `qlvb/web/` giao diện, `tests/` kiểm thử, `poc/` các bài kiểm chứng kỹ thuật, `docs/` hướng dẫn.
