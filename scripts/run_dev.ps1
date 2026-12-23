# Chạy QLVB từ mã nguồn trên Windows (sau khi đã chạy build_windows.ps1 một lần để có .venv).
#   scripts\run_dev.ps1            -> mở cửa sổ ứng dụng, dữ liệu ở .\QLVB_Data
#   scripts\run_dev.ps1 --browser  -> mở bằng trình duyệt
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
& "$Root\.venv\Scripts\python.exe" -m qlvb @args
