# Hướng dẫn cho lập trình viên QLVB

Tài liệu này đủ để một lập trình viên Python bất kỳ tiếp quản, sửa và build QLVB mà không cần công cụ AI.

## 1. Nguyên tắc kiến trúc

1. **Một cửa vào dữ liệu**: mọi đọc/ghi kho đi qua `services.store.Store`. API, worker, giao diện không tự viết SQL
   ghi dữ liệu (ngoại lệ có chủ đích: route chạy lại OCR).
2. **DB là sự thật nghiệp vụ, đĩa là sự thật nội dung**. Mọi di chuyển tệp trong kho đi qua `pending_ops`
   (ghi ý định, đổi chỗ trên đĩa, cập nhật DB rồi xóa ý định). Mở lại sau mất điện sẽ hoàn tất/hủy (`recover_pending`).
3. **STT bất biến**: cấp một lần khi nạp, không đổi, không dùng lại.
4. **Khóa**: một kết nối SQLite dùng chung, mọi truy cập bọc trong `with store.lock:`; ghi bọc trong `store.tx()`.
5. **Lỗi nghiệp vụ** ném `errors.QlvbError` với câu tiếng Việt cho người dùng đọc; API trả HTTP 400.
   Lỗi không mong đợi trả 500 với lời nhắn chung và ghi chi tiết vào `QLVB_Data/logs/qlvb.log`.
6. **Không phụ thuộc mạng/AI**. Không thêm thư viện gọi dịch vụ ngoài. Không dùng thư viện GPL/AGPL (ví dụ PyMuPDF)
   vì sản phẩm sẽ bán.

## 2. Các tầng

| Tầng | Thư mục | Được gọi tầng nào |
|---|---|---|
| Giao diện | `web/` | chỉ gọi API qua `fetch` (hàm `api()` trong app.js) |
| API | `api/` | `services`, `core`; mỗi nhóm route một tệp trong `api/routes/` |
| Nghiệp vụ | `services/` | `core`, `constants`, `errors` |
| Nền | `workers/` | `services` |
| Lõi | `core/` | thư viện chuẩn |
| Khởi động | `desktop/` | tất cả |

`Store` ghép từ các mixin: `FolderMixin` (thư mục), `DocumentMixin` (nạp, phiên bản, sửa, quét ổ), `RoutingMixin`
(quy tắc, gợi ý), `LifecycleMixin` (hết hiệu lực, thùng rác, nhãn, quan hệ), `SearchMixin` (FTS5, danh sách, thống kê).

## 3. Thêm một tính năng (quy trình chuẩn)

1. Thêm hằng số/danh mục vào `constants.py` nếu có.
2. Đổi lược đồ DB: tăng `SCHEMA_VERSION`, thêm câu lệnh vào `MIGRATIONS` trong `core/db.py` (chỉ thêm, không sửa câu cũ).
   Đổi cách lập chỉ mục tìm kiếm: tăng `FTS_VERSION` trong `constants.py`, kho tự lập lại chỉ mục khi mở.
3. Viết nghiệp vụ trong mixin phù hợp ở `services/`. Kiểm tra đầu vào, ném `QlvbError` khi sai.
4. Thêm route trong `api/routes/<nhóm>.py`, mô hình đầu vào trong `api/schemas.py`.
5. Thêm giao diện trong `web/app.js`. Mọi chữ người dùng nhập phải qua `esc()` khi chèn HTML.
6. Viết kiểm thử: `tests/unit` cho hàm lõi, `tests/scenarios` cho tình huống người dùng (dùng `User` trong `kit.py`;
   fixture `user` tự kiểm bất biến kho sau mỗi ca), `tests/e2e` nếu có thao tác giao diện mới.
7. Chạy `ruff check src tests` và `pytest`. Cập nhật `docs/HUONG_DAN.txt` và `CHANGELOG.md`, tăng `__version__`.

## 4. Kiểm thử

```sh
pytest -m "not e2e"                      # nhanh, chạy được trên Windows/Linux, không cần trình duyệt
pip install playwright && playwright install chromium
pytest                                   # đủ, gồm cả giao diện
QLVB_CHROMIUM=/duong/dan/chrome pytest   # dùng Chrome có sẵn thay vì tải Chromium
python scripts/junit_summary.py reports/junit.xml   # bảng tóm tắt theo nhóm (sau khi chạy với --junitxml)
```

Bất biến kho kiểm sau mỗi tình huống (`tests/scenarios/kit.py: check_invariants`): STT không trùng, mọi văn bản có
tệp tồn tại, tên tệp hợp lệ trên Windows, đường dẫn ≤ 218 ký tự, không còn thao tác dở, SQLite integrity ok.

## 5. Thư viện và phiên bản

- `requirements.txt`: thư viện chạy, khóa đúng phiên bản. `requirements-dev.txt`: công cụ phát triển.
- `requirements-lock-win.txt`: toàn bộ phụ thuộc gián tiếp của bản Windows đã kiểm thử (dùng làm ràng buộc `-c`).
- Nâng cấp: sửa số phiên bản, chạy `scripts/build_windows.ps1`, kiểm thử đạt và tự kiểm bản đóng gói đạt mới commit.

## 6. Phát hành

- Trên máy: `scripts/build_windows.ps1` tạo `QLVB-portable-win64.zip`.
- Trên GitHub: đẩy lên nhánh `main` hoặc `mvp-*`, workflow `Build Windows Portable` chạy kiểm thử Linux (cả giao diện),
  build Windows bằng cùng script, chạy tình huống trên Windows, quét Defender rồi tạo bản phát hành `build-N`.

## 7. Gỡ lỗi tại máy người dùng

- Nhật ký: `QLVB_Data/logs/qlvb.log` (xoay vòng 5 tệp x 1 MB). Xin người dùng gửi tệp này kèm mô tả.
- Chạy có console để xem lỗi: `QLVB.exe --browser` hoặc từ mã nguồn `python -m qlvb --browser`.
- Tự kiểm bản đóng gói: `QLVB.exe --selftest report.json`.
