# QLVB — Quản lý văn bản chạy trên máy

Phần mềm quản lý văn bản cho văn phòng nhỏ, chạy hoàn toàn trên máy Windows dạng Portable (giải nén là chạy).
Không cần máy chủ, không cần Internet, **không dùng AI hay dịch vụ ngoài nào**: mọi xử lý (tìm kiếm, OCR, gợi ý thư mục)
chạy tại máy bằng thuật toán cố định.

- Lõi: Python 3.12, SQLite (WAL + FTS5), FastAPI chỉ nghe 127.0.0.1 kèm token phiên.
- Giao diện: HTML/JS thuần trong cửa sổ pywebview (Edge WebView2).
- OCR: Tesseract + gói tiếng Việt, chạy nền.

## Build trên máy Windows (không cần GitHub)

```powershell
# Cần: Python 3.12 (python.org), tùy chọn Tesseract (github.com/UB-Mannheim/tesseract/wiki) để kèm OCR
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
# Kết quả: QLVB-portable-win64.zip ở thư mục gốc repo
```

Script tự tạo `.venv`, cài đúng phiên bản thư viện đã khóa, kiểm tra mã, chạy toàn bộ kiểm thử, đóng gói, kèm OCR,
tự kiểm bản đóng gói rồi nén. GitHub Actions gọi đúng script này nên bản build trên máy và trên GitHub giống nhau.

## Chạy khi phát triển

```powershell
scripts\run_dev.ps1 --browser          # Windows, sau khi build một lần để có .venv
```
```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt && .venv/bin/pip install -e . --no-deps
.venv/bin/python -m qlvb --browser --root ./QLVB_Data
.venv/bin/python -m pytest -m "not e2e"   # kiểm thử nghiệp vụ + tình huống người dùng
```

## Cây thư mục

```
src/qlvb/
  constants.py, errors.py, config.py, logging_setup.py   hằng số, lỗi nghiệp vụ, đường dẫn chạy, nhật ký
  core/        db.py (lược đồ + migration), vnnorm.py (bỏ dấu tiếng Việt), paths.py (đặt tên tệp), shell.py, utils.py
  services/    store.py ghép các phần nghiệp vụ: folders, documents, routing, lifecycle, search;
               extract.py (đọc chữ PDF/DOCX/XLSX), reconcile.py (đối soát đĩa), backup.py (sao lưu, xuất sổ)
  workers/     ocr.py (OCR nền), inbox.py (thư mục nhận tự động)
  api/         app.py, security.py, context.py, jobs.py, schemas.py, routes/ (state, documents, files, folders, operations)
  desktop/     launcher.py (điểm vào QLVB.exe), bridge.py (hộp thoại Windows), selftest.py
  web/         index.html, app.css, app.js
tests/
  unit/, api/  kiểm thử lõi
  scenarios/   12 nhóm tình huống người dùng không rành công nghệ (kit.py: vai người dùng + kiểm bất biến kho)
  e2e/         kiểm thử giao diện thật bằng Chromium (Playwright)
packaging/     QLVB.spec (PyInstaller), run_qlvb.py
scripts/       build_windows.ps1, run_dev.ps1, run_dev.sh, junit_summary.py
docs/          HUONG_DAN.txt (người dùng), PHAT_TRIEN.md (lập trình viên)
poc/           các bài kiểm chứng kỹ thuật ban đầu (lưu tham khảo)
```

Xem `docs/PHAT_TRIEN.md` để biết quy ước code, cách thêm tính năng, nâng phiên bản thư viện và phát hành.
