# QLVB — Quản lý văn bản

Ứng dụng quản lý văn bản chạy trên máy cá nhân, dữ liệu nằm trong thư mục kho
do người dùng chọn. MVP dựng trên lõi PoC (`poc/`: tìm FTS5 không dấu,
Reconciler chống trùng, OCR tiếng Việt, đóng gói Windows).

## Tính năng (MVP 0.1.0)

- **Bể chứa hàng loạt**: thảy cả loạt file (hoặc cả thư mục) vào, phần mềm tự phân loại loại/số/ngành kèm lý do/cấp/thư mục đích 3 cấp ngành › cấp › loại/tên chuẩn/hạn; bản trùng tự loại, bấm **Lưu tất cả tệp sẵn sàng** là lưu hết + tự vào sổ, có **Hoàn tác đợt vừa lưu**.
- **Nhận văn bản kéo-thả**: tự trích chữ (txt/md/csv, docx/xlsx/pptx, pdf),
  gợi ý loại văn bản, số hiệu, ngày, trích yếu, hạn xử lý và tên file theo
  quy ước; người dùng duyệt/sửa rồi mới lưu. File trùng nội dung (SHA-256)
  bị chặn, không lưu hai bản.
- **Cây thư mục chuẩn** theo năm: `00. Văn bản mới` … `08. Quần chúng`, tạo 1 bấm.
- **Sổ văn bản đi/đến**: tự đánh số sổ theo chiều và năm.
- **Việc & hạn**: trích hạn từ nội dung ("trước ngày …"), màn hình quá hạn /
  hôm nay / sắp tới.
- **Tìm không dấu** toàn văn (FTS5 trên bản đã bỏ dấu) + xem trước nội dung.
- **Sao lưu 1 bấm**: nén toàn bộ kho + CSDL kèm `MANIFEST.json` chứa SHA-256
  từng file để kiểm tra khi khôi phục.

## Chạy

Không cần cài thư viện ngoài (Python ≥ 3.10, thư viện chuẩn).
Muốn trích chữ PDF tốt hơn: `pip install PyMuPDF`.

```bash
python -m qlvb --kho kho-qlvb --port 8765
# Mở http://127.0.0.1:8765
```

Giao diện chỉ nghe `127.0.0.1` — không mở ra mạng LAN. Trao đổi file với điện
thoại qua LAN/QR chỉ làm khi có xác thực + mã hóa (xem lộ trình).

## Kiểm thử

```bash
python -m unittest discover -s tests -v
python -I poc/test_vnnorm.py
```

CI (`.github/workflows/ci.yml`) chạy test trên Ubuntu + Windows cho mỗi lần
push. Workflow PoC Windows nặng (50.000 văn bản, OCR, đóng gói) chạy tay bằng
`workflow_dispatch`; các bước không còn `continue-on-error` nên lỗi là đỏ thật.

## Lộ trình

Báo cáo tuần/tháng xuất Word; kiểm thể thức + thư viện mẫu theo Nghị định 30;
lọc trùng/links văn bản liên quan; hoàn tác lần lưu; bộ cài Windows ký số;
mã hóa kho (SQLCipher + Argon2id đã kiểm chứng ở PoC); trao đổi điện thoại
qua LAN có xác thực.
