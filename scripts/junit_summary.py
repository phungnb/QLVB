"""In tóm tắt kết quả kiểm thử từ tệp JUnit XML (dùng cho GitHub Actions và báo cáo)."""
import sys
import xml.etree.ElementTree as ET
from collections import Counter


def main(path):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252 không in được tiếng Việt
    root = ET.parse(path).getroot()
    suites = root.iter("testsuite")
    total = Counter()
    groups = Counter()
    failed = []
    for s in suites:
        for c in s.iter("testcase"):
            cls = c.get("classname", "")
            group = cls.split(".")[-1] if cls else "?"
            status = "passed"
            if c.find("failure") is not None or c.find("error") is not None:
                status = "failed"
                failed.append(f"{cls}::{c.get('name')}")
            elif c.find("skipped") is not None:
                status = "skipped"
            total[status] += 1
            groups[(group, status)] += 1
    print(f"## Kết quả kiểm thử: {total['passed']} đạt, {total['failed']} lỗi, {total['skipped']} bỏ qua\n")
    print("| Nhóm | Đạt | Lỗi | Bỏ qua |\n|---|---|---|---|")
    for g in sorted({g for g, _ in groups}):
        print(f"| {g} | {groups[(g, 'passed')]} | {groups[(g, 'failed')]} | {groups[(g, 'skipped')]} |")
    if failed:
        print("\n### Ca lỗi\n" + "\n".join(f"- {f}" for f in failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
