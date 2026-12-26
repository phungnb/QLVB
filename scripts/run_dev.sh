#!/usr/bin/env sh
# Chạy QLVB từ mã nguồn trên Linux/macOS (chế độ trình duyệt). Lần đầu:
#   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt && .venv/bin/pip install -e . --no-deps
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec "$ROOT/.venv/bin/python" -m qlvb --browser "$@"
