# -*- coding: utf-8 -*-
"""报表输出：命令行摘要 + 自包含 HTML 报表。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import db


def fetch_batch_summary(conn) -> list[dict]:
    return db.query_all(conn, "SELECT * FROM v_batch_summary ORDER BY batch_id DESC")


def fetch_sku_sales(conn) -> list[dict]:
    return db.query_all(
        conn,
        "SELECT * FROM v_sku_sales WHERE total_qty > 0 ORDER BY total_qty DESC, total_amount DESC",
    )


def fetch_low_stock(conn) -> list[dict]:
    return db.query_all(
        conn,
        """SELECT sku, product_name, stock_qty, safety_stock
           FROM goods WHERE stock_qty < safety_stock ORDER BY stock_qty ASC""",
    )


def fetch_totals(conn) -> dict:
    row = db.query_one(
        conn,
        """SELECT COUNT(DISTINCT b.id) batches,
                  COALESCE(SUM(i.qty), 0)    qty,
                  COALESCE(SUM(i.amount), 0) amount
           FROM import_batches b
           LEFT JOIN order_items i ON i.batch_id = b.id
           WHERE b.status IN ('imported','archived')""",
    )
    return row or {"batches": 0, "qty": 0, "amount": 0}


def print_console(conn) -> None:
    """终端摘要。"""
    batches = fetch_batch_summary(conn)
    sales = fetch_sku_sales(conn)
    low = fetch_low_stock(conn)
    totals = fetch_totals(conn)

    print("\n========== 批次总览 ==========")
    print(f"{'批次':<22}{'状态':<10}{'SKU数':<7}{'件数':<7}{'金额':<12}")
    for b in batches:
        print(f"{b['batch_label']:<22}{b['status']:<10}"
              f"{b['sku_count'] or 0:<7}{b['total_qty'] or 0:<7}{float(b['total_amount'] or 0):<12.2f}")

    print("\n========== SKU 销量 ==========")
    print(f"{'SKU':<16}{'数量':<7}{'金额':<12}商品")
    for s in sales:
        print(f"{s['sku']:<16}{s['total_qty']:<7}{float(s['total_amount']):<12.2f}{s['product_name']}")

    print("\n========== 库存预警 ==========")
    if not low:
        print("无低库存商品")
    for g in low:
        print(f"{g['sku']:<16}库存 {g['stock_qty']:<4}安全线 {g['safety_stock']:<4}{g['product_name']}")

    print(f"\n累计：{totals['batches']} 个批次，{totals['qty']} 件，"
          f"{float(totals['amount']):.2f}")


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>Ozon 导单系统 · 运行报表</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:32px; background:#f5f6f8;
         font-family: -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; color:#1f2329; }}
  h1 {{ font-size:22px; margin:0 0 4px; }}
  .sub {{ color:#8a9099; font-size:13px; margin-bottom:24px; }}
  .cards {{ display:flex; gap:16px; margin-bottom:24px; flex-wrap:wrap; }}
  .card {{ flex:1; min-width:180px; background:#fff; border-radius:10px; padding:18px 20px;
           box-shadow:0 1px 3px rgba(0,0,0,.06); }}
  .card .k {{ font-size:12px; color:#8a9099; margin-bottom:8px; }}
  .card .v {{ font-size:26px; font-weight:600; }}
  .card .v small {{ font-size:13px; font-weight:400; color:#8a9099; margin-left:4px; }}
  h2 {{ font-size:15px; margin:28px 0 10px; }}
  table {{ width:100%; border-collapse:collapse; background:#fff; border-radius:10px;
           overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,.06); }}
  th, td {{ padding:10px 14px; font-size:13px; text-align:left; border-bottom:1px solid #eef0f3; }}
  th {{ background:#fafbfc; color:#646a73; font-weight:500; }}
  tr:last-child td {{ border-bottom:none; }}
  td.num {{ font-variant-numeric: tabular-nums; }}
  .tag {{ display:inline-block; padding:2px 8px; border-radius:10px; font-size:12px; }}
  .ok {{ background:#e8f7ee; color:#14a44d; }}
  .warn {{ background:#fff4e5; color:#d97706; }}
  .bad {{ background:#fdecec; color:#d93026; }}
  .foot {{ margin-top:28px; color:#a0a6ad; font-size:12px; }}
</style>
</head>
<body>
  <h1>Ozon 订单导入系统 · 运行报表</h1>
  <div class="sub">数据源：MySQL 独立库 ozon_import　|　生成时间：{generated}</div>

  <div class="cards">
    <div class="card"><div class="k">已入库批次</div><div class="v">{batches}<small>批</small></div></div>
    <div class="card"><div class="k">累计件数</div><div class="v">{qty}<small>件</small></div></div>
    <div class="card"><div class="k">累计金额</div><div class="v">{amount}<small>累计</small></div></div>
    <div class="card"><div class="k">库存预警</div><div class="v">{low_count}<small>个 SKU</small></div></div>
  </div>

  <h2>批次台账</h2>
  <table>
    <tr><th>批次</th><th>状态</th><th>订单号</th><th>文件件数</th><th>页眉件数</th><th>解析件数</th><th>SKU 数</th><th>金额</th></tr>
    {batch_rows}
  </table>

  <h2>SKU 销量汇总</h2>
  <table>
    <tr><th>SKU</th><th>商品名称</th><th>类目</th><th>出现批次</th><th>累计件数</th><th>累计金额</th><th>当前库存</th></tr>
    {sales_rows}
  </table>

  <h2>库存预警</h2>
  <table>
    <tr><th>SKU</th><th>商品名称</th><th>当前库存</th><th>安全库存</th><th>状态</th></tr>
    {low_rows}
  </table>

  <div class="foot">本报表由系统自动生成，数据全部来自本地 MySQL 库，不涉及任何外部表格或第三方接口。</div>
</body>
</html>
"""


def _status_tag(status: str) -> str:
    cls = {"imported": "ok", "archived": "ok", "parsed": "warn",
           "importing": "warn", "rejected": "bad"}.get(status, "warn")
    return f'<span class="tag {cls}">{status}</span>'


def render_html(conn, out_path: Path) -> Path:
    batches = fetch_batch_summary(conn)
    sales = fetch_sku_sales(conn)
    low = fetch_low_stock(conn)
    totals = fetch_totals(conn)

    batch_rows = "\n".join(
        f"<tr><td>{b['batch_label']}</td><td>{_status_tag(b['status'])}</td>"
        f"<td>{b['order_no'] or '-'}</td><td class='num'>{b['file_total']}</td>"
        f"<td class='num'>{b['pdf_total'] if b['pdf_total'] is not None else '-'}</td>"
        f"<td class='num'>{b['parsed_total'] if b['parsed_total'] is not None else '-'}</td>"
        f"<td class='num'>{b['sku_count'] or 0}</td>"
        f"<td class='num'>{float(b['total_amount'] or 0):.2f}</td></tr>"
        for b in batches
    ) or "<tr><td colspan='8'>暂无批次</td></tr>"

    sales_rows = "\n".join(
        f"<tr><td>{s['sku']}</td><td>{s['product_name']}</td><td>{s['category']}</td>"
        f"<td class='num'>{s['batch_count']}</td><td class='num'>{s['total_qty']}</td>"
        f"<td class='num'>{float(s['total_amount']):.2f}</td>"
        f"<td class='num'>{s['stock_qty']}</td></tr>"
        for s in sales
    ) or "<tr><td colspan='7'>暂无销量数据</td></tr>"

    low_rows = "\n".join(
        f"<tr><td>{g['sku']}</td><td>{g['product_name']}</td>"
        f"<td class='num'>{g['stock_qty']}</td><td class='num'>{g['safety_stock']}</td>"
        f"<td>{'<span class=\"tag bad\">缺货</span>' if g['stock_qty'] == 0 else '<span class=\"tag warn\">偏低</span>'}</td></tr>"
        for g in low
    ) or "<tr><td colspan='5'>无低库存商品</td></tr>"

    html = HTML_TEMPLATE.format(
        generated=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        batches=totals["batches"], qty=totals["qty"],
        amount=f"{float(totals['amount']):,.2f}",
        low_count=len(low),
        batch_rows=batch_rows, sales_rows=sales_rows, low_rows=low_rows,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path
