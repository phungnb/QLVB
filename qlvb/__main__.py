import argparse
from .server import serve

p = argparse.ArgumentParser(prog="qlvb", description="QLVB — quản lý văn bản")
p.add_argument("--kho", default="kho-qlvb", help="thư mục kho văn bản")
p.add_argument("--port", type=int, default=8765)
a = p.parse_args()
serve(a.kho, a.port)
