# -*- coding: utf-8 -*-
"""命令行入口。

用法：
    python -m src.cli import [--dry-run]   扫描收件目录并导单
    python -m src.cli report [--html PATH] 输出报表（终端 + HTML）
    python -m src.cli status               查看批次与库存概况
"""
from __future__ import annotations

import argparse
import sys

from . import db
from .config import INBOX_DIR, OUTPUT_DIR, PROJECT_ROOT
from .importer import import_batch
from .pdf_parser import discover_batches
from .reporter import print_console, render_html


def cmd_import(args) -> int:
    batches = discover_batches(INBOX_DIR)
    if not batches:
        print(f"收件目录没有完整批次：{INBOX_DIR}")
        print("每个批次需要 ozon-<件数>.pdf、ozon-<件数>-1.pdf、ozon-<件数>-2.pdf 三份文件")
        return 1

    print(f"发现 {len(batches)} 个完整批次，开始处理"
          + ("（dry-run：只解析不写库）" if args.dry_run else ""))
    failed = 0
    for label, batch in batches.items():
        print(f"\n---------- 批次 {label} ----------")
        result = import_batch(label, batch, dry_run=args.dry_run)
        status = result["status"]

        if status == "dry-run":
            print(f"✓ 解析通过：{result['parsed_total']} 件 / {len(result['rows'])} 个 SKU 行")
            for row in result["rows"]:
                print(f"    {row['sku']:<18}× {row['qty']:<4}备注：{row['note'] or '-'}")
        elif status == "imported":
            print(f"✓ 已入库：订单 {result['order_no']}，{result['rows']} 行 / "
                  f"{result['qty']} 件 / 金额 {result['amount']}")
            print(f"  数量校验：文件名 {result['file_total']} = 页眉 {result['pdf_total']} "
                  f"= 逐行 {result['parsed_total']}")
            print(f"  PDF 已归档：{'、'.join(result['archived'])}")
        elif status == "skipped":
            print(f"→ {result['message']}")
        else:
            failed += 1
            print(f"✗ 已拦截：{result['message']}")
            for m in result.get("missing", []):
                print(f"    缺号 {m['raw']}×{m['qty']}，候选：{'、'.join(m['candidates']) or '无'}")

    if args.dry_run:
        print("\ndry-run 结束，未写入数据库。")
    return 0 if failed == 0 else 2


def cmd_report(args) -> int:
    conn = db.get_connection()
    try:
        print_console(conn)
        out = render_html(conn, args.html or (OUTPUT_DIR / "report.html"))
        print(f"\nHTML 报表已生成：{out.relative_to(PROJECT_ROOT) if out.is_relative_to(PROJECT_ROOT) else out}")
    finally:
        conn.close()
    return 0


def cmd_status(args) -> int:
    conn = db.get_connection()
    try:
        rows = db.query_all(
            conn,
            """SELECT status, COUNT(*) n FROM import_batches GROUP BY status""",
        )
        print("批次状态统计：")
        for r in rows:
            print(f"  {r['status']:<10}{r['n']}")
        g = db.query_one(conn, "SELECT COUNT(*) n, COALESCE(SUM(stock_qty),0) s FROM goods")
        print(f"商品库：{g['n']} 个 SKU，总库存 {g['s']}")
    finally:
        conn.close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ozon-import", description="Ozon 订单导入系统（MySQL 独立版）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_import = sub.add_parser("import", help="扫描收件目录并导入")
    p_import.add_argument("--dry-run", action="store_true", help="只解析校验，不写数据库")
    p_import.set_defaults(func=cmd_import)

    p_report = sub.add_parser("report", help="生成报表")
    p_report.add_argument("--html", type=str, default="", help="HTML 输出路径")
    p_report.set_defaults(func=cmd_report)

    p_status = sub.add_parser("status", help="查看状态")
    p_status.set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
