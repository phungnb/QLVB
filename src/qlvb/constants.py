"""Hằng số và danh mục dùng chung (giá trị lưu trong DB là khóa tiếng Anh không dấu)."""
POOL_DIR = "_00_BE_CHUA"
TRASH_DIR = ".trash"
TRASH_DAYS = 30
VALIDITY = {"CON_HIEU_LUC": "Còn hiệu lực", "HET_HIEU_LUC": "Hết hiệu lực", "BI_THAY_THE": "Bị thay thế", "NHAP": "Bản nháp"}
FLOWS = {"DEN": "Đến", "DI": "Đi", "NOI_BO": "Nội bộ"}
# Nhãn phân loại độ mật (không phải mã hóa). Chuỗi rỗng ở văn bản/thư mục = kế thừa cấp trên.
SECRECY = {"KHONG_MAT": "Không mật", "NOI_BO": "Nội bộ", "MAT": "Mật", "TOI_MAT": "Tối mật"}
RELATIONS = {"THAY_THE": "Thay thế", "SUA_DOI": "Sửa đổi", "BO_SUNG": "Bổ sung", "BAI_BO": "Bãi bỏ", "LIEN_QUAN": "Liên quan"}
TASK_STATUS = {"CHUA_XU_LY": "Chưa xử lý", "DA_XONG": "Đã xong"}
EDITABLE = ("doc_number", "doc_type", "flow", "doc_date", "summary", "issuer", "signer",
            "received_no", "sent_no", "received_date", "validity", "notes", "effective_date", "expiry_date", "secrecy",
            "due_date", "task_status", "assignee")
DATE_FIELDS = ("doc_date", "received_date", "effective_date", "expiry_date", "due_date")
RULE_KINDS = {"NUMBER_CONTAINS": "Số ký hiệu chứa", "KEYWORD": "Có cụm từ", "ANY_WORD": "Có bất kỳ từ nào",
              "ALL_WORDS": "Có tất cả các từ", "REGEX": "Khớp biểu thức (regex)"}
MAX_DEPTH = 4
RELEVANCE_LIMIT = 5000  # trên ngưỡng này, xếp theo liên quan quá chậm (PoC: ~11 µs/kết quả)
FTS_VERSION = "2"  # tăng khi đổi cách lập chỉ mục -> tự lập lại chỉ mục khi mở
