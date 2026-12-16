# -*- coding: utf-8 -*-
"""SKU 归一化与商品库匹配。

匹配策略（按优先级，只有唯一命中才自动采纳，避免串货）：
  1. 归一化后完全相等          NX-HM-102 = NX-HM-102
  2. 颜色后缀拆分后相等        NX-EL-202BLK -> NX-EL-202 + 备注"黑色"
  3. 短后缀拆分后相等          NX-KT-501-1 -> NX-KT-501（仅当基础号仍能唯一命中）
  4. 归一化后唯一包含匹配      NXOF402 -> NX-OF-402（跨格式差异）
多个候选一律不猜，返回候选清单交由人工确认。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# 英文/俄文颜色后缀（写在货号尾部）
COLOR_SUFFIXES = (
    ("BLACK", "黑色"), ("BLK", "黑色"),
    ("WHITE", "白色"), ("WHT", "白色"),
    ("BLUE", "蓝色"), ("RED", "红色"), ("GREEN", "绿色"),
    ("YELLOW", "黄色"), ("PINK", "粉色"), ("PURPLE", "紫色"),
    ("GRAY", "灰色"), ("GREY", "灰色"), ("BEIGE", "米色"),
    ("SILVER", "银色"), ("GOLD", "金色"),
)

# 商品名称中的颜色词
COLOR_WORDS = (
    ("酒红", "酒红色"), ("咖啡", "棕色"), ("棕", "棕色"), ("褐色", "棕色"),
    ("米白", "米白色"), ("米色", "米色"), ("黑色", "黑色"), ("白色", "白色"),
    ("蓝色", "蓝色"), ("红色", "红色"), ("绿色", "绿色"), ("黄色", "黄色"),
    ("粉色", "粉色"), ("紫色", "紫色"), ("灰色", "灰色"), ("橙色", "橙色"),
    ("银色", "银色"), ("金色", "金色"), ("透明", "透明"),
    ("black", "黑色"), ("white", "白色"), ("blue", "蓝色"), ("red", "红色"),
    ("green", "绿色"), ("pink", "粉色"), ("gray", "灰色"), ("grey", "灰色"),
    ("beige", "米色"), ("silver", "银色"), ("gold", "金色"),
)

# 这些前缀的货号不允许"删掉后缀"来匹配，防止 JR/311 系列串款
PROTECTED_PREFIXES = ("JR", "311")


@dataclass
class Resolved:
    raw_sku: str
    sku: str = ""              # 命中商品库的货号
    note: str = ""             # 颜色/变体备注
    candidates: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.sku)


def compact(sku: str) -> str:
    """归一化键：去空格/横杠/下划线，转小写。用于跨格式比较。"""
    s = (sku or "").strip()
    s = s.replace("—", "-").replace("–", "-")
    return re.sub(r"[\s\-_]+", "", s).lower()


def detect_color(text: str) -> str:
    """从商品名称识别颜色。"""
    low = (text or "").lower()
    for word, color in COLOR_WORDS:
        if word in low:
            return color
    return ""


def split_variant(raw: str) -> tuple[str, str]:
    """拆分颜色后缀，返回 (基础货号, 颜色)。识别不到时原样返回。"""
    upper = raw.upper().replace(" ", "")
    for suffix, color in COLOR_SUFFIXES:
        if upper.endswith(suffix) and len(upper) > len(suffix) + 1:
            base = raw[: len(raw.replace(" ", "")) - len(suffix)].rstrip(" -_")
            # 基础货号必须还有字母数字，避免把 "WHITE" 本体拆空
            if re.search(r"[A-Za-z0-9]", base):
                return base, color
    return raw, ""


def strip_short_suffix(raw: str) -> str:
    """去掉形如 -1 / -A 的短后缀（至少两个横杠才处理）。"""
    if raw.count("-") < 2:
        return raw
    base, _, tail = raw.rpartition("-")
    if tail and len(tail) <= 3 and re.fullmatch(r"[A-Za-z0-9]+", tail):
        if raw.upper().startswith(PROTECTED_PREFIXES):
            return raw
        return base
    return raw


class GoodsIndex:
    """商品库内存索引：归一化键 -> 货号列表。"""

    def __init__(self, goods_rows: list[dict]):
        self.by_compact: dict[str, list[str]] = {}
        self.name: dict[str, str] = {}
        self.color: dict[str, str] = {}
        for row in goods_rows:
            sku = row["sku"]
            self.by_compact.setdefault(compact(sku), []).append(sku)
            self.name[sku] = row.get("product_name") or ""
            self.color[sku] = row.get("color") or ""

    def _unique(self, candidates: list[str]) -> str:
        uniq = sorted(set(candidates))
        return uniq[0] if len(uniq) == 1 else ""

    def _lookup(self, text: str) -> str:
        return self._unique(self.by_compact.get(compact(text), []))

    def _fuzzy(self, text: str) -> str:
        """跨格式差异的唯一匹配：computed key 互相包含。"""
        key = compact(text)
        if len(key) < 3:
            return ""
        hits = []
        for gkey, skus in self.by_compact.items():
            if gkey == key or gkey.endswith(key) or key.endswith(gkey):
                if min(len(gkey), len(key)) / max(len(gkey), len(key)) >= 0.6:
                    hits.extend(skus)
        return self._unique(hits)

    def resolve(self, raw_sku: str) -> Resolved:
        raw = (raw_sku or "").strip()
        result = Resolved(raw_sku=raw)

        # 1) 归一化精确匹配
        hit = self._lookup(raw)
        if hit:
            result.sku = hit
            result.note = self.color.get(hit) or detect_color(self.name.get(hit, ""))
            return result

        # 2) 颜色后缀拆分
        base, color = split_variant(raw)
        if color and base != raw:
            hit = self._lookup(base) or self._fuzzy(base)
            if hit:
                result.sku = hit
                # 备注优先用商品库名称/颜色字段，其次用后缀识别结果
                result.note = (self.color.get(hit)
                               or detect_color(self.name.get(hit, ""))
                               or color)
                return result

        # 3) 短后缀拆分
        base = strip_short_suffix(raw)
        if base != raw:
            hit = self._lookup(base)
            if hit:
                result.sku = hit
                result.note = self.color.get(hit) or detect_color(self.name.get(hit, ""))
                return result

        # 4) 唯一模糊匹配
        hit = self._fuzzy(raw)
        if hit:
            result.sku = hit
            result.note = self.color.get(hit) or detect_color(self.name.get(hit, ""))
            return result

        # 未命中：给出候选，便于人工判断是否商品库缺号
        key = compact(raw)
        result.candidates = sorted({
            sku for gkey, skus in self.by_compact.items()
            if key[:4] and (key[:4] in gkey or gkey[:4] in key)
            for sku in skus
        })[:5]
        return result
