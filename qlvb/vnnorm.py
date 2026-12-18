"""Chuẩn hóa tiếng Việt cho tìm kiếm: NFC -> bỏ dấu từng ký tự, đ->d, chữ thường.
Giữ nguyên độ dài chuỗi NFC (1 ký tự vào = 1 ký tự ra) để ánh xạ vị trí trích đoạn về văn bản gốc."""
import unicodedata

_cache = {}

def _fold(ch: str) -> str:
    r = _cache.get(ch)
    if r is None:
        if ch in "đĐ":
            r = "d"
        else:
            base = unicodedata.normalize("NFD", ch)[0]
            r = base.lower() if len(base.lower()) == 1 else ch.lower()[:1] or ch
        _cache[ch] = r
    return r

def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)

_TABLE = None

def _table():
    global _TABLE
    if _TABLE is None:
        t = {}
        for cp in list(range(0x41, 0x5B)) + list(range(0xC0, 0x250)) + list(range(0x1E00, 0x1F00)):
            ch = chr(cp); f = _fold(ch)
            if f != ch: t[cp] = f
        _TABLE = t
    return _TABLE

def fold(s: str) -> str:
    """Văn bản đầu vào phải là NFC; trả về chuỗi cùng độ dài (str.translate chạy trong C)."""
    return s.translate(_table())

def norm(s: str) -> str:
    return fold(nfc(s))
