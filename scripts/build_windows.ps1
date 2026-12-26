<#
.SYNOPSIS
  Build QLVB Portable trên máy Windows, không cần GitHub, không cần dịch vụ AI.

.DESCRIPTION
  1. Tạo môi trường ảo .venv (Python 3.12) và cài đúng phiên bản thư viện đã khóa.
  2. Kiểm tra mã (ruff) và chạy toàn bộ kiểm thử (pytest).
  3. Đóng gói QLVB.exe bằng PyInstaller (packaging\QLVB.spec).
  4. Kèm Tesseract OCR + dữ liệu tiếng Việt (nếu máy đã cài Tesseract).
  5. Tự kiểm bản đóng gói (QLVB.exe --selftest) và nén thành QLVB-portable-win64.zip.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
  powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1 -SkipTests -NoOcr
#>
param(
    [switch]$SkipTests,     # bỏ qua kiểm thử (không khuyến nghị)
    [switch]$NoOcr,         # không kèm Tesseract
    [string]$Python = "py -3.12",
    [string]$TesseractDir = "C:\Program Files\Tesseract-OCR"
)
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }

Step "Chuẩn bị môi trường .venv"
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Invoke-Expression "$Python -m venv .venv"
}
$py = Join-Path $Root ".venv\Scripts\python.exe"
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -r requirements.txt -r requirements-dev.txt -c requirements-lock-win.txt --quiet
& $py -m pip install -e . --no-deps --quiet

if (-not $SkipTests) {
    Step "Kiểm tra mã (ruff)"
    & $py -m ruff check src tests
    if ($LASTEXITCODE -ne 0) { throw "ruff báo lỗi" }
    Step "Chạy kiểm thử (pytest)"
    & $py -X utf8 -m pytest -m "not e2e"
    if ($LASTEXITCODE -ne 0) { throw "Kiểm thử thất bại" }
}

Step "Đóng gói QLVB.exe"
Remove-Item build, dist -Recurse -Force -ErrorAction SilentlyContinue
& $py -m PyInstaller --noconfirm packaging\QLVB.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller lỗi" }

if (-not $NoOcr) {
    Step "Kèm Tesseract OCR"
    if (-not (Test-Path "$TesseractDir\tesseract.exe")) {
        Write-Warning "Chưa thấy $TesseractDir\tesseract.exe. Cài Tesseract (https://github.com/UB-Mannheim/tesseract/wiki) hoặc chạy với -NoOcr. Bản build sẽ không có OCR."
    } else {
        $dst = "dist\QLVB\tesseract"
        Copy-Item $TesseractDir $dst -Recurse
        Remove-Item "$dst\tessdata\*" -Recurse -Force
        Copy-Item "$TesseractDir\tessdata\configs" "$dst\tessdata\configs" -Recurse -ErrorAction SilentlyContinue
        $cache = "packaging\tessdata_cache"
        New-Item -ItemType Directory -Force $cache | Out-Null
        foreach ($lang in "vie", "osd") {
            $f = "$cache\$lang.traineddata"
            if (-not (Test-Path $f)) {
                Invoke-WebRequest "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main/$lang.traineddata" -OutFile $f
            }
            Copy-Item $f "$dst\tessdata\"
        }
        Get-ChildItem $dst -Filter "unins*" | Remove-Item -Force
        Remove-Item "$dst\doc" -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Step "Tự kiểm bản đóng gói"
$report = Join-Path $env:TEMP "qlvb_selftest.json"
$p = Start-Process -FilePath "dist\QLVB\QLVB.exe" -ArgumentList "--selftest", $report -Wait -PassThru
Get-Content $report
if ($p.ExitCode -ne 0) { throw "Tự kiểm thất bại" }

Step "Nén gói Portable"
Copy-Item docs\HUONG_DAN.txt dist\QLVB\HUONG_DAN.txt
Remove-Item QLVB-portable-win64.zip -ErrorAction SilentlyContinue
Compress-Archive -Path dist\QLVB -DestinationPath QLVB-portable-win64.zip
$mb = [math]::Round((Get-Item QLVB-portable-win64.zip).Length / 1MB, 1)
Write-Host "`nXong: $Root\QLVB-portable-win64.zip ($mb MB)" -ForegroundColor Green
