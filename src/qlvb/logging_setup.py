"""Nhật ký: ghi vào <dữ liệu>/logs/qlvb.log, xoay vòng 5 tệp x 1 MB. Người dùng gửi tệp này khi báo lỗi."""
import logging
import logging.handlers
import os
import sys


def setup(root=None, level=logging.INFO):
    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s")
    logger = logging.getLogger()
    logger.setLevel(level)
    for h in list(logger.handlers):
        logger.removeHandler(h)
    if root:
        d = os.path.join(root, "logs")
        os.makedirs(d, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(os.path.join(d, "qlvb.log"), maxBytes=1 << 20, backupCount=5,
                                                  encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    if sys.stderr:  # bản --windowed không có console
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        sh.setLevel(logging.WARNING)
        logger.addHandler(sh)
    return logger
