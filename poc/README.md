# PoC QLVB: kết quả và cách chạy

Mục tiêu: kiểm chứng 3 rủi ro trước khi viết ứng dụng thật.
Số liệu Linux đo trong container 4 nhân, RAM 15 GB, ổ ảo (2026-12-18). Số liệu Windows lấy từ workflow `PoC Windows` (thư mục `reports/` trong artifact).

## 1. Tìm kiếm FTS5 — `fts_bench.py`
Dữ liệu tổng hợp: 50.000 văn bản, trung bình ~13 KB chữ/văn bản (log-normal), tổng 675 MB chữ.
Thiết kế: FTS5 *contentless* chỉ chứa chữ đã bỏ dấu; văn bản gốc nén zlib ở bảng riêng; trích đoạn dựng bằng Python
(chuẩn hóa `vnnorm` giữ nguyên vị trí ký tự nên ánh xạ được về văn bản có dấu). DB: 384 MB. Nạp: 157 s.

| Truy vấn | Số kết quả | Xếp theo liên quan (bm25) p50 | Xếp theo mới nhất + đếm + 20 trích đoạn p50 / p95 |
|---|---|---|---|
| quyết định | 50.000 | 794 ms | 43 / 45 ms |
| dieu dong can bo | 49.996 | 628 ms | 27 / 39 ms |
| hợp đồng gia công thanh toán | 48.241 | 408 ms | 28 / 29 ms |
| "phòng cháy chữa cháy" | 12.268 | 102 ms | 74 / 86 ms |
| Mazak (từ hiếm) | 12.214 | 12 ms | 39 / 40 ms |
| nghiệm* (tiền tố) | 49.615 | 52 ms | 19 / 23 ms |
| 125/TB-2026 (số hiệu) | 2 | 2 ms | 2 / 2 ms |

**Kết luận:** xếp theo bm25 tốn ~11 µs mỗi kết quả, nên với từ phổ biến không đạt mốc 50 ms (chậm 8–16 lần).
Quyết định thiết kế: mặc định xếp theo ngày mới nhất; chỉ xếp theo liên quan khi số kết quả < 5.000 (đếm chỉ mất 5–37 ms).
Cụm từ chính xác ở 74–86 ms là chấp nhận được cho thao tác gõ Enter, không dùng cho tìm-khi-gõ.

## 2. Reconciler + nhật ký thao tác — `reconciler.py`, `test_reconciler.py`
6 ca chạy cùng lúc, tất cả đạt: sửa tại chỗ kiểu Office (tệp tạm → đổi tên đè) → `MODIFIED`; đổi tên tệp và đổi tên thư mục → `RELINKED` (3);
đổi tên + sửa → `SUGGEST_LINK` (không tự nối, chờ người dùng xác nhận); bản sao trùng → `DUPLICATE`; tệp lạ → `NEW`; xóa tay → `MISSING_FILE`.
Tệp khóa `~$` của Office được bỏ qua. Chạy lại lần 2 không báo lại và không băm lại.

Kill tiến trình (os._exit) ở 2 điểm: sau khi ghi `pending_ops` → khôi phục bằng ROLL_BACK; sau khi đã di chuyển tệp → ROLL_FORWARD. DB và đĩa khớp trong cả hai ca.

Hiệu năng Linux: 50.000 tệp, lượt nhanh (chỉ stat size+mtime) 0,36 s, băm 0 tệp; SHA-256 ~1.150 MB/s.
Cần số Windows: NTFS + Defender thường chậm hơn nhiều lần.

**Chính sách đề xuất khi tệp bị sửa ngoài app:** không tạo phiên bản mới tự động (nội dung cũ đã mất);
cập nhật SHA, ghi audit_logs, gắn nhãn "Đã sửa ngoài ứng dụng" và lập chỉ mục lại toàn văn.

## 3. Đóng gói Windows — `win/`
- `selftest_app.py` (đóng gói PyInstaller onedir): SQLCipher có FTS5 và mã hóa thật, Argon2id, AES-256-GCM, PyMuPDF, chuẩn hóa tiếng Việt.
  Linux (chưa đóng gói): đạt hết; SQLCipher 4.20.0, FTS5 chạy, sqlite thường không mở được, không thấy chuỗi đánh dấu trên đĩa;
  Argon2id (64 MB, t=3) 78 ms; AES-GCM 5 MB 3 ms.
- `ocr_test.py`: Tesseract 5.3.4 + `vie` (tessdata_fast), ảnh A4 200 dpi **tổng hợp**: trang sạch CER 0 %, 0,7 s;
  trang làm xấu giống scan CER 3,1 %, 0,8 s (lỗi chủ yếu là ký tự rác từ nhiễu, dấu thanh giữ đúng). Vẫn cần thử 20 trang scan thật.
- `webview_cache_test.py`: mở PDF có chuỗi đánh dấu trong WebView2, rồi dò chuỗi đó trong thư mục dữ liệu WebView, `%TEMP%`, `%LOCALAPPDATA%`.
- Workflow còn đo kích thước gói, quét Defender lên exe và đọc phiên bản WebView2 của máy chạy.

## Cách chạy
```
python -I poc/test_vnnorm.py
python -I poc/test_reconciler.py --perf 50000
python -I poc/fts_bench.py --docs 50000 --db %TEMP%\b.db
```
