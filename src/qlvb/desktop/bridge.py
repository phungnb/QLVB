"""Hàm Python gọi được từ JavaScript qua window.pywebview.api (hộp thoại Windows thật)."""


class Bridge:
    """Mọi thuộc tính công khai đều bị pywebview duyệt đệ quy để dựng window.pywebview.api.
    Cửa sổ phải để ở thuộc tính có dấu "_": nếu để công khai, pywebview duyệt cả cây đối tượng .NET của cửa sổ
    từ luồng phụ, sinh hàng chục lỗi và có lúc treo, khiến nút "Nạp tệp" không bao giờ hoạt động."""

    def __init__(self):
        self._window = None

    def pick_folder(self):
        import webview
        r = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def pick_files(self):
        import webview
        r = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True)
        return list(r) if r else []


