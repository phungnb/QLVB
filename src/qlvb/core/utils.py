"""Tiện ích nhỏ dùng chung."""
import datetime
import hashlib


def sha256_file(path, buf=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(buf)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def now_iso():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
