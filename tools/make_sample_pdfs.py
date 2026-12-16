# -*- coding: utf-8 -*-
"""生成脱敏的 Ozon 风格样例 PDF（拣货单 / 根据商品 / 标签）。

所有商品名、货号、价格、仓库、日期均为虚构，仅用于让系统可独立运行演示。
版式与 Ozon 后台导出的报表一致：页眉件数 + 商品/货号/数量三列，
货号列在右、数量列在最右，用于验证"按坐标取列"的解析逻辑。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

BUILD = Path(__file__).resolve().parent / "_build"
INBOX = Path(__file__).resolve().parents[1] / "samples" / "inbox"

# 虚构批次：批次标识 -C/-D，件数 5 和 4，商品、日期、仓库均为演示值
BATCHES = [
    {
        "batch": "20260210-C",
        "num": "5",
        "date": "10.02.2026",
        "warehouse": "演示仓 C",
        "rows": [
            ("沥水篮 双层 灰色", "NX-HM-101", 2),
            ("迷你加湿器 300ml", "NX-EL-201", 1),
            ("猫抓板 瓦楞 加厚", "NX-PT-301", 1),
            ("中性笔 0.5mm 黑色 10支", "NX-OF-402", 1),
        ],
    },
    {
        "batch": "20260211-D",
        "num": "4",
        "date": "11.02.2026",
        "warehouse": "演示仓 D",
        "rows": [
            ("桌面小风扇 USB 静音", "NX-EL-202BLK", 2),
            ("文件收纳盒 A4 蓝色", "NX-OF-401", 1),
            ("硅胶铲 耐高温 红色", "NX-KT-501", 1),
        ],
    },
]

STYLE = """
@page { size: A4; margin: 14mm 12mm; }
body { font-family: "Noto Sans CJK SC", "Noto Sans", sans-serif; color:#111; font-size:12px; }
.head { display:flex; justify-content:space-between; align-items:baseline; border-bottom:1px solid #bbb; padding-bottom:6px; }
.brand { font-size:20px; font-weight:700; letter-spacing:1px; }
.title { color:#555; font-size:12px; }
.meta { margin:10px 0 4px; font-size:12px; line-height:1.9; }
table { width:100%; border-collapse:collapse; margin-top:8px; }
th { text-align:left; color:#444; font-weight:600; border-bottom:1px solid #999; padding:6px 4px; font-size:11px; }
td { border-bottom:1px solid #ddd; padding:7px 4px; vertical-align:top; font-size:12px; }
.c-no { width:6%; }
.c-name { width:52%; }
.c-sku { width:20%; font-family:"Noto Sans Mono", monospace; }
.c-qty { width:10%; text-align:right; }
.c-extra { width:12%; text-align:right; }
.foot { margin-top:12px; color:#888; font-size:10px; }
"""


def page_html(title: str, meta: dict, head: str, rows: list[str]) -> str:
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>{STYLE}</style></head><body>
<div class="head"><div class="brand">Ozon</div><div class="title">{title} / Отчёт по товарам</div></div>
<div class="meta">货件数量: {meta['total']}<br>日期: {meta['date']}　仓库: {meta['warehouse']}<br>配送服务: Ozon</div>
<table><tr>{head}</tr>{''.join(rows)}</table>
<div class="foot">Отчёт сформирован автоматически. 演示数据，非真实业务单据。</div>
</body></html>"""


def render(html: str, out_pdf: Path) -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    html_path = BUILD / (out_pdf.stem + ".html")
    html_path.write_text(html, encoding="utf-8")
    cmd = [
        "chromium", "--headless", "--disable-gpu", "--no-sandbox",
        "--no-pdf-header-footer", f"--print-to-pdf={out_pdf}", html_path.as_uri(),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    INBOX.mkdir(parents=True, exist_ok=True)
    for cfg in BATCHES:
        total = sum(r[2] for r in cfg["rows"])
        meta = {"total": total, "date": cfg["date"], "warehouse": cfg["warehouse"]}
        stem = f"ozon-{cfg['batch']}__{cfg['num']}"

        # 1) 拣货单：每个包裹一行，含标签号
        pick_rows = []
        tag = 9000
        for name, sku, qty in cfg["rows"]:
            for _ in range(qty):
                tag += 7
                pick_rows.append(
                    f"<tr><td class='c-no'>{len(pick_rows) + 1}</td><td class='c-name'>{name}</td>"
                    f"<td class='c-sku'>{sku}</td><td class='c-qty'>1</td>"
                    f"<td class='c-extra'>{tag}</td></tr>"
                )
        render(
            page_html("拣货单", meta,
                      "<th class='c-no'>№</th><th class='c-name'>商品</th>"
                      "<th class='c-sku'>Артикул</th><th class='c-qty'>Количество</th><th class='c-extra'>标签</th>",
                      pick_rows),
            INBOX / f"{stem}.pdf",
        )

        # 2) 根据商品：按 SKU 聚合，导入系统读这一份
        sum_rows = [
            f"<tr><td class='c-no'>{i}</td><td class='c-name'>{name}</td>"
            f"<td class='c-sku'>{sku}</td><td class='c-qty'>{qty}</td></tr>"
            for i, (name, sku, qty) in enumerate(cfg["rows"], 1)
        ]
        render(
            page_html("根据商品", meta,
                      "<th class='c-no'>№</th><th class='c-name'>商品</th>"
                      "<th class='c-sku'>Артикул</th><th class='c-qty'>Количество</th>",
                      sum_rows),
            INBOX / f"{stem}-1.pdf",
        )

        # 3) 标签：每个包裹一个标签
        label_rows = [
            f"<tr><td class='c-no'>{i}</td><td class='c-name'>{name}</td>"
            f"<td class='c-sku'>{sku}</td><td class='c-qty'>1</td>"
            f"<td class='c-extra'>{9100 + i * 13}</td></tr>"
            for i, (name, sku, _) in enumerate(cfg["rows"] * 2, 1)
        ]
        render(
            page_html("标签", meta,
                      "<th class='c-no'>№</th><th class='c-name'>商品</th>"
                      "<th class='c-sku'>Артикул</th><th class='c-qty'>Количество</th><th class='c-extra'>标签</th>",
                      label_rows),
            INBOX / f"{stem}-2.pdf",
        )

        print(f"已生成批次 {stem}：{total} 件，{len(cfg['rows'])} 个 SKU")

    shutil.rmtree(BUILD, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
