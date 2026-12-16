# -*- coding: utf-8 -*-
"""核心逻辑自检：解析、数量校验、SKU 匹配、幂等指纹。

运行：python3 tests/run_checks.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import db  # noqa: E402
from src.importer import batch_fingerprint, load_goods_index  # noqa: E402
from src.pdf_parser import parse_items, validate_batch  # noqa: E402

ARCHIVE = ROOT / "samples" / "archive"
LABEL = "ozon-20260210-C__5"
SUMMARY = ARCHIVE / f"{LABEL}-1.pdf"

passed = 0
failed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS  {name}  {detail}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def main() -> int:
    print("== 1. 解析：货号列/数量列严格取值 ==")
    items = parse_items(SUMMARY)
    check("解析出 4 个 SKU 行", len(items) == 4, str(items))
    check("合计 5 件", sum(q for _, q in items) == 5, f"total={sum(q for _, q in items)}")
    check("商品标题里的参数未被当成货号",
          all("ml" not in sku.lower() and "a4" not in sku.lower() for sku, _ in items))

    print("\n== 2. 数量三方校验 ==")
    ok, info = validate_batch(LABEL, "5", items, SUMMARY)
    check("文件名=页眉=逐行 时通过", ok, str(info))

    ok, info = validate_batch("ozon-demo-mismatch", "4", items, SUMMARY)
    check("文件名件数与页眉不符时拦截", not ok, info.get("reason", ""))

    ok, info = validate_batch(LABEL, "5", items[:-1], SUMMARY)
    check("逐行合计少于应发时拦截", not ok, info.get("reason", ""))

    ok, info = validate_batch(LABEL, "5", items + [("NX-XX-9999", 1)], SUMMARY)
    check("逐行合计多于应发时拦截", not ok, info.get("reason", ""))

    print("\n== 3. SKU 匹配（读真实商品库）==")
    conn = db.get_connection()
    try:
        index = load_goods_index(conn)
    finally:
        conn.close()

    r = index.resolve("NX-EL-202BLK")
    check("颜色后缀拆分", r.sku == "NX-EL-202" and r.note == "黑色",
          f"-> {r.sku} / {r.note}")

    r = index.resolve("NX-HM-102")
    check("精确命中不误拆", r.sku == "NX-HM-102", f"-> {r.sku} / {r.note}")

    r = index.resolve("NXOF402")
    check("跨格式归一化匹配", r.sku == "NX-OF-402", f"-> {r.sku}")

    r = index.resolve("NX-KT-501")
    check("标准货号精确匹配", r.sku == "NX-KT-501", f"-> {r.sku}")

    r = index.resolve("NOT-EXIST-99")
    check("缺号不瞎猜", not r.ok, f"candidates={r.candidates}")

    print("\n== 4. 幂等指纹 ==")
    paths = {
        "拣货单": ARCHIVE / f"{LABEL}.pdf",
        "根据商品": SUMMARY,
        "标签": ARCHIVE / f"{LABEL}-2.pdf",
    }
    fp1 = batch_fingerprint(paths)
    fp2 = batch_fingerprint(paths)
    check("同一批文件指纹一致", fp1 == fp2, fp1[:16] + "...")
    check("指纹为 64 位十六进制", len(fp1) == 64)

    print(f"\n结果：通过 {passed} 项，失败 {failed} 项")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
