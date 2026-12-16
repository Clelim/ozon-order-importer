# -*- coding: utf-8 -*-
"""Ozon PDF 解析：批次发现、页眉件数、货号列/数量列严格解析。

设计原则
--------
1. 只从"根据商品"PDF 右侧的货号列 + 数量列取值，绝不从商品标题里猜 SKU，
   否则 "48 шт"、"IP20"、"220V" 这类参数会被误识别成货号或数量。
2. 以数量列的每个数字作为行锚点，再用相邻锚点中线切分每一行的纵向区间，
   这样商品名换行也不会串行。
3. 解析结果必须与文件名件数、PDF 页眉件数三方一致，否则整批锁定。
"""
from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path

import pdfplumber

from .config import MAX_LINE_QTY, REQUIRED_KINDS

# 部分 PDF 字体的 FontBBox 缺失会让 pdfminer 刷大量无关警告，这里只保留错误级别
logging.getLogger("pdfminer").setLevel(logging.ERROR)

# ozon-20260210-C__5.pdf / ...-1.pdf / ...-2.pdf
# 也兼容不带批次标识的 ozon-<件数>.pdf 形式
BATCH_FILE_RE = re.compile(
    r"^ozon-(?:(?P<batch>[A-Za-z0-9][A-Za-z0-9_-]*)__)?(?P<num>\d+)(?:-(?P<kind>[12]))?\.pdf$",
    re.IGNORECASE,
)

SKU_HEADER_WORDS = ("артикул", "sku", "货号", "vendor")
QTY_HEADER_WORDS = ("количество", "кол-во", "数量", "qty", "quantity")

TOTAL_PATTERNS = (
    r"货件数量\s*[:：]?\s*(\d+)",
    r"商品数量\s*[:：]?\s*(\d+)",
    r"发货商品数量\s*[:：]?\s*(\d+)",
    r"Количество\s+товаров\s*[:：]?\s*(\d+)",
)

CYRILLIC_OR_CJK = re.compile(r"[А-Яа-яЁё\u4e00-\u9fff]")


def kind_from_match(m: re.Match) -> str:
    """把文件名后缀映射成文件类型。"""
    kind = m.group("kind")
    if kind == "1":
        return "根据商品"
    if kind == "2":
        return "标签"
    return "拣货单"


def discover_batches(inbox: Path) -> dict[str, dict]:
    """扫描收件目录，返回 {批次标签: {num, paths}}。

    只有三份 PDF 齐全的批次才算完整，缺件或同类型重复都会被跳过并给出提示。
    """
    groups: dict[tuple, dict] = {}
    for path in sorted(inbox.glob("*.pdf")):
        m = BATCH_FILE_RE.match(path.name)
        if not m:
            continue
        key = (m.group("batch") or "", m.group("num"))
        group = groups.setdefault(key, {"num": m.group("num"), "batch": key[0], "paths": {}, "dup": []})
        kind = kind_from_match(m)
        if kind in group["paths"]:
            group["dup"].append(path.name)
        else:
            group["paths"][kind] = path

    batches: dict[str, dict] = {}
    for (batch, num), g in groups.items():
        label = f"ozon-{batch}__{num}" if batch else f"ozon-{num}"
        if g["dup"]:
            print(f"⚠ 批次 {label} 同类型文件重复：{'、'.join(g['dup'])}，已跳过")
            continue
        missing = [k for k in REQUIRED_KINDS if k not in g["paths"]]
        if missing:
            print(f"⚠ 批次 {label} 缺少 {'、'.join(missing)}，已跳过")
            continue
        g["label"] = label
        batches[label] = g
    return batches


def extract_declared_total(pdf_path: Path) -> int | None:
    """读取 PDF 页眉里声明的件数。"""
    return extract_meta(pdf_path)["total"]


_DATE_RE = re.compile(r"日\s*期\s*[:：]\s*(\d{2})\.(\d{2})\.(\d{4})")
_WAREHOUSE_RE = re.compile(r"仓\s*库\s*[:：]\s*([^\n\r]+)")


def _normalize_text(text: str) -> str:
    """NFKC 规范化：修掉 PDF 里常见的兼容字符（如「里」被映射成「⾥」）。"""
    return unicodedata.normalize("NFKC", text or "")


def extract_meta(pdf_path: Path) -> dict:
    """一次性读取页眉元信息：件数、下单日期、仓库。"""
    meta = {"total": None, "date": None, "warehouse": ""}
    try:
        with pdfplumber.open(pdf_path) as pdf:
            raw = "\n".join((p.extract_text() or "") for p in pdf.pages[:2])
    except Exception as exc:
        print(f"⚠ 读取页眉信息失败 {pdf_path.name}: {exc}")
        return meta

    text = _normalize_text(raw)

    for pattern in TOTAL_PATTERNS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            meta["total"] = int(m.group(1))
            break

    m = _DATE_RE.search(text)
    if m:
        day, month, year = m.groups()
        meta["date"] = f"{year}-{month}-{day}"

    m = _WAREHOUSE_RE.search(text)
    if m:
        value = m.group(1).split("配送")[0].strip()
        meta["warehouse"] = re.sub(r"\s+", " ", value)[:60]

    return meta


def _to_qty(text: str) -> int | None:
    """数量单元格只接受纯整数。"""
    text = (text or "").strip()
    if re.fullmatch(r"\d{1,5}", text):
        value = int(text)
        if 0 < value <= MAX_LINE_QTY:
            return value
    return None


def _pick_header(words: list[dict], keywords: tuple, min_x: float = 0.0) -> dict | None:
    """在同义表头词里挑最靠右的一个（Ozon 报表货号列在右侧）。"""
    hits = []
    for w in words:
        text = (w.get("text") or "").lower()
        if float(w.get("x0", 0)) < min_x:
            continue
        if any(k in text for k in keywords):
            hits.append(w)
    return max(hits, key=lambda w: float(w["x0"])) if hits else None


def parse_items(pdf_path: Path) -> list[tuple[str, int]]:
    """解析"根据商品"PDF，返回 [(货号, 数量)]，保持 PDF 原始行序。"""
    items: list[tuple[str, int]] = []

    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            words = page.extract_words(keep_blank_chars=False) or []
            if not words:
                continue

            width = float(page.width or 1)
            height = float(page.height or 1)

            sku_header = _pick_header(words, SKU_HEADER_WORDS, min_x=width * 0.45)
            qty_header = _pick_header(words, QTY_HEADER_WORDS)
            if not sku_header or not qty_header:
                continue

            sku_left = max(0.0, float(sku_header["x0"]) - 28)
            qty_left = max(0.0, float(qty_header["x0"]) - 12)
            sku_right = max(sku_left + 20, qty_left - 6)
            qty_right = width
            header_bottom = max(float(sku_header["bottom"]), float(qty_header["bottom"]))

            def center_y(w: dict) -> float:
                return (float(w["top"]) + float(w["bottom"])) / 2

            # 1) 数量列中的每个整数都是一个商品行锚点
            anchors: list[tuple[float, int]] = []
            for w in words:
                if float(w["top"]) <= header_bottom + 2:
                    continue
                if not (qty_left <= float(w["x0"]) <= qty_right):
                    continue
                qty = _to_qty(w.get("text", ""))
                if qty is not None:
                    anchors.append((center_y(w), qty))

            anchors.sort(key=lambda x: x[0])
            # 同一行可能被拆成多个词，y 相近的只保留第一个
            deduped: list[tuple[float, int]] = []
            for y, qty in anchors:
                if deduped and abs(y - deduped[-1][0]) <= 3:
                    continue
                deduped.append((y, qty))
            anchors = deduped

            # 2) 用相邻锚点中线切分每行，取出货号列文本
            for idx, (y, qty) in enumerate(anchors):
                row_top = header_bottom + 2 if idx == 0 else (anchors[idx - 1][0] + y) / 2
                row_bottom = height if idx == len(anchors) - 1 else (y + anchors[idx + 1][0]) / 2

                parts = []
                for w in words:
                    if float(w["top"]) <= header_bottom + 2:
                        continue
                    wy = center_y(w)
                    if not (row_top <= wy < row_bottom):
                        continue
                    x0 = float(w["x0"])
                    if not (sku_left <= x0 < sku_right):
                        continue
                    text = (w.get("text") or "").strip()
                    if not text or CYRILLIC_OR_CJK.search(text):
                        continue
                    parts.append((wy, x0, text))

                parts.sort(key=lambda p: (round(p[0], 1), p[1]))
                sku = " ".join(p[2] for p in parts).strip()
                sku = re.sub(r"\s{2,}", " ", sku)

                if len(sku) < 2:
                    continue
                # 纯数字只有在带分隔符时才算货号（如 667-1），否则多为序号
                if re.fullmatch(r"\d+", sku):
                    continue
                items.append((sku, qty))

    return items


def validate_batch(label: str, num: str, items: list[tuple[str, int]],
                   pdf_path: Path) -> tuple[bool, dict]:
    """三方数量校验：文件名件数 / PDF 页眉件数 / 逐行解析件数。"""
    file_total = int(num)
    pdf_total = extract_declared_total(pdf_path)
    parsed_total = sum(q for _, q in items)

    info = {"file_total": file_total, "pdf_total": pdf_total, "parsed_total": parsed_total}

    if pdf_total is not None and pdf_total != file_total:
        return False, {**info, "reason": f"文件名件数 {file_total} 与 PDF 页眉 {pdf_total} 不一致，请核对三份 PDF 是否同一批次"}

    expected = pdf_total if pdf_total is not None else file_total
    if parsed_total != expected:
        diff = expected - parsed_total
        detail = f"少 {diff} 件，可能有行未被识别" if diff > 0 else f"多 {-diff} 件，可能重复取行"
        return False, {**info, "reason": f"逐行解析 {parsed_total} 件与应发 {expected} 件不符（{detail}）"}

    if not items:
        return False, {**info, "reason": "未解析到任何货号与数量"}

    return True, {**info, "reason": ""}
