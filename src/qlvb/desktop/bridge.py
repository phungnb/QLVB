"""Hàm Python gọi được từ JavaScript qua window.pywebview.api (hộp thoại Windows thật)."""


class Bridge:
    def __init__(self):
        self.window = None

    def pick_folder(self):
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def pick_files(self):
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True)
        return list(r) if r else []


