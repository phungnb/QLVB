# Nhật ký thay đổi

## Chưa phát hành
- Bể chứa tự phân loại (Thêm > Bể chứa tự phân loại): chọn cả loạt tệp, máy đọc tên tệp và nội dung để gợi ý
  ngành (Đảng ủy, Chính quyền, Tuyên huấn…), cấp gửi (cấp trên, huyện, xã) và loại văn bản, kèm lý do
  ("thấy từ khóa chi bộ") và thư mục đích gợi ý (ưu tiên quy tắc tự xếp sẵn có, rồi thư mục tên khớp
  ngành/loại, không rõ thì để ở Bể chứa). Sửa được thư mục từng dòng, bấm "Lưu tất cả" một lần, tệp trùng
  nội dung (SHA-256) tự loại cả trùng trong đợt lẫn trùng với kho. "Hoàn tác đợt" đưa cả đợt vừa lưu vào
  Thùng rác, không xóa hẳn tệp. Bộ từ khóa ngành/cấp gửi/loại sửa được ngay trong hộp thoại, khớp không
  phân biệt dấu.
- Tạo cây thư mục mẫu theo năm (Thêm > Tạo cây thư mục mẫu): mẫu sửa được, mỗi dòng một đường dẫn,
  `{year}` thay bằng năm; chỉ tạo thư mục chưa có (khớp tên không dấu cùng cấp thì bỏ qua), báo số
  thư mục đã tạo/bỏ qua.
- Khôi phục từ gói sao lưu ngay trên giao diện (Thêm > "Khôi phục từ sao lưu"): liệt kê các gói trong
  thư mục backups, kiểm tra gói trước khi khôi phục (gói hỏng báo rõ tệp nào hỏng, thiếu manifest.json
  hoặc thiếu tệp trong gói cũng báo rõ), khôi phục ra thư mục mới/trống hẳn, không ghi đè kho đang dùng,
  có ghi nhật ký RESTORE_BACKUP.
- Màn hình Nhật ký thao tác (Thêm > Nhật ký thao tác): xem mọi thao tác đã ghi (nạp, sửa, chuyển
  thư mục, xóa, đổi tên thư mục, sao lưu...), lọc theo văn bản (STT hoặc id), loại thao tác,
  khoảng ngày và chữ tìm không dấu; xuất đúng bộ lọc đang xem ra Excel.
- Sổ đến và sổ đi tự đánh số: văn bản Đến được cấp Số đến, văn bản Đi được cấp Số đi tự động khi nạp
  hoặc khi đổi chiều, đếm riêng theo từng năm. Số đã cấp không cấp lại kể cả khi văn bản bị xóa vĩnh viễn.
  Sửa tay được ở bảng chi tiết; trùng số cùng chiều, cùng năm sẽ bị chặn và báo rõ. Menu Thêm có
  "Xuất sổ đến (.xlsx)" và "Xuất sổ đi (.xlsx)" theo năm.
- Nhãn độ mật 4 cấp (Không mật, Nội bộ, Mật, Tối mật) cho văn bản và thư mục: văn bản chưa đặt riêng
  thì kế thừa từ thư mục cha gần nhất có đặt. Lọc ở "Lọc thêm", gõ nhanh `mat:mat`, `mat:"tối mật"`,
  `mat:noi-bo`; đặt hàng loạt cho nhiều văn bản; đổi độ mật có ghi nhật ký. Đây chỉ là nhãn phân loại,
  không mã hóa: tệp vẫn mở được bằng Explorer.
- Hoàn tác thao tác gần nhất: nút "Hoàn tác" trên thanh trên cùng (hoặc Ctrl+Z) quay lại thao tác
  vừa làm — chuyển thư mục, sửa thông tin hàng loạt, đưa vào Thùng rác, đổi tên thư mục.
  Bấm nhiều lần lùi dần qua các thao tác trước. Rê chuột lên nút để xem thao tác sắp hoàn tác.
  Chuyển thư mục tự động theo quy tắc khi nạp tệp không tính là thao tác để hoàn tác.
- Hạn xử lý văn bản: mỗi văn bản có Hạn xử lý, Trạng thái (Chưa xử lý/Đã xong) và Người xử lý (tùy chọn)
  ở bảng chi tiết. Khi nạp, máy tự gợi ý hạn từ nội dung ("trước ngày 15/01/2027", "chậm nhất ngày ...",
  "trong thời hạn 10 ngày") — chỉ gợi ý, không ghi đè hạn người dùng đã nhập. Cột trái thêm mục
  "Việc cần xử lý": Quá hạn / Hôm nay / 7 ngày tới kèm số đếm; nút "Đánh dấu xong" ở bảng chi tiết và
  khi chọn nhiều dòng (có ghi nhật ký). Tìm nhanh bằng cú pháp han:qua-han, han:hom-nay, han:7-ngay,
  han:da-xong, han:15/01/2027. Dữ liệu cũ tự nâng cấp (migration 3), văn bản cũ mặc định Chưa xử lý.

## 0.4.1 (23/12/2026)
- Mở tệp bằng phần mềm có sẵn trên máy (trình duyệt, Adobe, Foxit, Word...): nút "Mở" trên từng dòng kết quả,
  nút "Mở tệp" ở bảng chi tiết, bấm đúp STT, bấm một vị trí từ khóa.
- Đang tìm kiếm thì PDF mở thẳng đúng trang có từ khóa với Edge, Chrome, Cốc Cốc, Firefox, Adobe, Foxit, SumatraPDF;
  phần mềm khác mở trang đầu và QLVB nhắc số trang. Từ khóa được lọc ký tự trước khi đưa vào dòng lệnh.
- Cột Tệp rộng hơn để nút "Mở" không bị che.
- Sửa lỗi thỉnh thoảng nút "+ Nạp tệp" và "Chọn thư mục" không phản hồi sau khi mở phần mềm (2 trong khoảng 9 lần
  chạy thử trên Windows): pywebview duyệt cả cây đối tượng cửa sổ qua cầu nối JS và có lúc treo. Cầu nối nay chỉ lộ 2 hàm.

## 0.4.0 (23/12/2026)

### Tìm kiếm và truy xuất
- "Lọc thêm": khoảng ngày văn bản, loại, nơi gửi/nhận, người ký (khớp từ đầu một từ, không dấu), dạng tệp.
- Cú pháp gõ trong ô tìm: `so: loai: noigui: ky: tu: den: nam: duoi: nhan:`; bộ lọc đang áp dụng hiện thành nhãn,
  gõ sai (ngày không có thật, thiếu giá trị) báo bằng lời.
- PDF lưu dấu ngắt trang: kết quả ghi "Tr. N", ô "Vị trí có từ khóa" liệt kê mọi chỗ xuất hiện, bấm để nhảy đúng trang;
  PDF nạp từ bản cũ vẫn tính được trang từ tệp. Word/txt: tô sáng và cuộn tới từng vị trí.
- Gõ nhiều từ không ngoặc kép: ưu tiên tô cả cụm, không có cụm mới tô từng từ.
- Xuất danh sách kết quả tìm ra Excel, giữ thứ tự đang xem, kèm cột trang và đoạn có từ khóa.

### Sửa lỗi (phát hiện khi thử QLVB.exe thật trên Windows)
- Chuyển thư mục, xóa vào thùng rác, khôi phục khi tệp đang mở trong Word: báo "đang mở" nhưng dữ liệu vẫn đổi,
  văn bản nằm một nơi còn tệp nằm nơi khác. Nay chuyển tệp trước, ghi dữ liệu sau; văn bản nhiều phiên bản
  hỏng giữa chừng thì trả các tệp đã chuyển về chỗ cũ; chọn nhiều văn bản thì chuyển được bao nhiêu báo bấy nhiêu.
- Sửa số ký hiệu/trích yếu khi tệp đang mở: thông tin vẫn lưu, không báo lỗi (tên tệp đổi ở lần sửa sau).
- Nhật ký bị lấp bởi hàng chục lỗi vô hại "window.native" của pywebview mỗi lần mở cửa sổ.
- Kiểm thử chập chờn trên Windows: tệp docx mẫu đổi byte khi tạo vắt qua mốc 2 giây.

### Kiểm thử
- Nhóm 12: 135 tình huống tìm nâng cao; 11 ca giao diện mới; 6 ca tệp đang mở kiểm cả trạng thái dữ liệu.
- `tests/windows`: đóng vai người dùng với QLVB.exe thật trên Windows (WebView2, hộp thoại Mở tệp, gõ kiểu Unikey,
  IME, tệp bị khóa kiểu Word, máy scan ghi chậm/tệp tạm, kéo-thả từ Explorer), chụp màn hình.

## 0.3.0 (23/12/2026)

### Cấu trúc
- Mã nguồn chuyển sang `src/qlvb/` chia tầng `core / services / workers / api / desktop / web`; `store.py` 924 dòng tách
  thành 5 phần nghiệp vụ; `api.py` tách thành các nhóm route.
- `pyproject.toml`, thư viện khóa phiên bản, `scripts/build_windows.ps1` build trọn gói trên máy (CI dùng cùng script).
- Nhật ký lỗi ghi vào `QLVB_Data/logs/qlvb.log`. Lỗi không mong đợi không còn lộ chi tiết kỹ thuật ra giao diện.
- 473 ca tình huống người dùng (11 nhóm), 30 ca giao diện thật trên trình duyệt, 17 ca lõi.

### Sửa lỗi (phát hiện qua kiểm thử tình huống)
- Regex dạng `(a+)+$` trong quy tắc làm treo phần mềm khi nạp tệp: chặn khi tạo và khi chạy.
- Quét cả ổ chứa thư mục QLVB nạp lại chính sao lưu, sổ đã xuất, nhật ký, thư viện của phần mềm: nay bỏ qua.
- Xuất sổ Excel: chữ bắt đầu bằng `=`, `+`, `-`, `@` thành công thức chạy được; ký tự điều khiển làm hỏng xuất sổ.
- Quy tắc "có bất kỳ từ nào: hợp đồng, phụ lục" khớp lẻ từng tiếng ("hợp", "đồng"), xếp nhầm thư mục.
- Khôi phục tệp từ Recycle Bin vẫn bị báo "Mất tệp".
- Kéo tệp sang thư mục khác, hoặc đổi tên thư mục ngay trong Explorer: văn bản/thư mục trong phần mềm nay đi theo.
- Đổi tên thư mục, chuyển, xóa khi tệp đang mở bằng Word: báo "tệp đang mở" thay vì lỗi hệ thống.
- Ngày không có thật (31/02, tháng 13) được lưu; nay chặn. Giao diện hiểu thêm 5/3/26, 05.03.2026, 05032026.
- Ngày hết hiệu lực trước ngày có hiệu lực được lưu; nay chặn. Gia hạn văn bản đã tự hết hiệu lực trả lại "Còn hiệu lực".
- Tìm "125" hoặc "QĐ-CTY" không ra văn bản số "125/QĐ-CTY"; gõ dở "nghiem th" không ra gì; tìm trong Thùng rác không ra gì.
- Tạo được hai thư mục trùng tên cùng cấp (bấm đúp); đổi tên trùng thư mục khác.
- Nhãn "DuAnA" và "duana" thành hai nhãn; số đếm nhãn tính cả văn bản đã xóa.
- Quan hệ thay thế vòng tròn A thay B, B thay A; gỡ quan hệ thay thế không trả lại hiệu lực cho văn bản cũ.
- Trích yếu/số ký hiệu dán từ Word mang theo xuống dòng, dấu cách thừa.
- Tệp tên chỉ có đuôi (".docx") không đọc được nội dung.
- Inbox: tệp rỗng 0 byte thành văn bản rỗng; thư mục con không được dọn; mất thư mục inbox gây lỗi.
- Đối soát: xử lý sự kiện khi tệp đã bị xóa tiếp, nạp tệp lạ thất bại làm tệp kẹt trong thư mục data, nối lại bằng tệp
  không tồn tại, thêm phiên bản bằng đường dẫn sai: đều gây lỗi hệ thống, nay báo rõ.
- Giao diện hiện "[object Object]" hoặc "Lỗi 401" khi dữ liệu sai/phiên hết hạn; nay thông báo tiếng Việt.
- Máy không có ứng dụng mở tệp: báo rõ thay vì lỗi hệ thống.

### Tính năng nhỏ
- Cảnh báo trùng số ký hiệu trong bảng chi tiết.
- Quy tắc trùng lặp không lưu hai lần.

## 0.2.0 (18/12/2026)
- Ngày có hiệu lực/hết hiệu lực, tự hết hiệu lực, mục sắp hết hạn; thư mục inbox cho máy scan; quy tắc ANY_WORD,
  ALL_WORDS, REGEX; gợi ý thư mục học từ lịch sử.

## 0.1.0
- MVP nội bộ.
