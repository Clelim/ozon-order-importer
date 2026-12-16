# -*- coding: utf-8 -*-
"""批次导入：解析 → 校验 → SKU 匹配 → 幂等事务写入 → 归档。

幂等设计
--------
三份 PDF 的内容哈希作为批次指纹，import_batches.fingerprint 上有唯一约束。
同一批文件无论跑多少次，只要指纹相同就直接跳过；
明细表另有 (batch_id, sku, note) 唯一约束作为第二道防线。
"""
from __future__ import annotations

import hashlib
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path

from . import db
from .config import ARCHIVE_DIR, REQUIRED_KINDS
from .pdf_parser import extract_meta, parse_items, validate_batch
from .sku_resolver import GoodsIndex


def batch_fingerprint(paths: dict[str, Path]) -> str:
    """按固定顺序拼接三份文件内容，算 SHA-256。"""
    digest = hashlib.sha256()
    for kind in REQUIRED_KINDS:
        digest.update(kind.encode("utf-8"))
        digest.update(paths[kind].read_bytes())
    return digest.hexdigest()


def load_goods_index(conn) -> GoodsIndex:
    return GoodsIndex(db.query_all(conn, "SELECT sku, product_name, color FROM goods"))


def merge_lines(resolved: list[dict]) -> list[dict]:
    """同一 SKU + 同一备注合并数量。"""
    merged: dict[tuple[str, str], dict] = {}
    for r in resolved:
        key = (r["sku"], r["note"])
        if key in merged:
            merged[key]["qty"] += r["qty"]
        else:
            merged[key] = dict(r)
    return list(merged.values())


def archive_files(paths: dict[str, Path]) -> list[str]:
    """把已入库的三份 PDF 移入归档目录，重名自动加序号。"""
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    moved = []
    for kind in REQUIRED_KINDS:
        src = paths[kind]
        dst = ARCHIVE_DIR / src.name
        seq = 1
        while dst.exists():
            dst = ARCHIVE_DIR / f"{src.stem}_{seq}{src.suffix}"
            seq += 1
        shutil.move(str(src), str(dst))
        moved.append(dst.name)
    return moved


def import_batch(label: str, batch: dict, dry_run: bool = False) -> dict:
    """处理一个完整批次，返回结果字典。"""
    paths = batch["paths"]
    num = batch["num"]
    summary_pdf = paths["根据商品"]

    with db.transaction() as conn:
        fingerprint = batch_fingerprint(paths)

        existing = db.query_one(
            conn,
            "SELECT id, status FROM import_batches WHERE fingerprint = %s",
            (fingerprint,),
        )
        if existing and existing["status"] in ("imported", "archived"):
            return {"label": label, "status": "skipped",
                    "message": f"该批次已入库（状态 {existing['status']}），跳过"}

        items = parse_items(summary_pdf)
        meta = extract_meta(summary_pdf)
        ok, info = validate_batch(label, num, items, summary_pdf)

        if not ok:
            if not dry_run:
                _upsert_batch(conn, existing, label, fingerprint, info, "rejected", info["reason"])
            return {"label": label, "status": "rejected", "message": info["reason"], **info}

        index = load_goods_index(conn)
        resolved, missing = [], []
        for raw_sku, qty in items:
            r = index.resolve(raw_sku)
            if not r.ok:
                missing.append({"raw": raw_sku, "qty": qty, "candidates": r.candidates})
                continue
            resolved.append({"raw": raw_sku, "sku": r.sku, "note": r.note, "qty": qty})

        if missing:
            reason = "商品库缺号：" + "、".join(f"{m['raw']}×{m['qty']}" for m in missing)
            if not dry_run:
                _upsert_batch(conn, existing, label, fingerprint, info, "rejected", reason)
            return {"label": label, "status": "rejected", "message": reason,
                    "missing": missing, **info}

        lines = merge_lines(resolved)

        if dry_run:
            return {"label": label, "status": "dry-run", "rows": lines,
                    "meta": meta, **info}

        batch_id = _upsert_batch(conn, existing, label, fingerprint, info, "importing", "")
        order_no = _unique_order_no(conn, label)
        order_id = db.execute(
            conn,
            """INSERT INTO orders
               (batch_id, order_no, platform, order_date, warehouse, total_qty, status)
               VALUES (%s, %s, 'Ozon', %s, %s, %s, '待发货')""",
            (batch_id, order_no, meta["date"] or date.today().isoformat(),
             meta["warehouse"], sum(r["qty"] for r in lines)),
        )
        order_id = conn.insert_id()

        total_amount = 0.0
        for r in lines:
            price = db.query_one(conn, "SELECT price FROM goods WHERE sku = %s", (r["sku"],))
            unit_price = float(price["price"]) if price else 0.0
            conn.cursor().execute(
                """INSERT INTO order_items
                   (order_id, batch_id, sku, qty, unit_price, note)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (order_id, batch_id, r["sku"], r["qty"], unit_price, r["note"]),
            )
            conn.cursor().execute(
                """INSERT INTO inventory_log (batch_id, sku, change_qty, reason)
                   VALUES (%s, %s, %s, '订单出库')""",
                (batch_id, r["sku"], -r["qty"]),
            )
            conn.cursor().execute(
                "UPDATE goods SET stock_qty = GREATEST(stock_qty - %s, 0) WHERE sku = %s",
                (r["qty"], r["sku"]),
            )
            total_amount += r["qty"] * unit_price

        db.execute(
            conn,
            "UPDATE import_batches SET status='imported', imported_at=NOW() WHERE id=%s",
            (batch_id,),
        )

    # 事务提交成功后再归档文件；即使归档失败也不影响已入库数据
    moved = []
    try:
        moved = archive_files(paths)
        with db.transaction() as conn:
            db.execute(conn, "UPDATE import_batches SET status='archived' WHERE fingerprint=%s",
                       (fingerprint,))
    except Exception as exc:
        print(f"⚠ 数据已入库，但归档 PDF 失败：{exc}")

    return {
        "label": label, "status": "imported", "order_no": order_no,
        "batch_id": batch_id, "rows": len(lines),
        "qty": sum(r["qty"] for r in lines), "amount": round(total_amount, 2),
        "archived": moved, **info,
    }


def _upsert_batch(conn, existing, label, fingerprint, info, status, reason) -> int:
    """批次台账写入或更新，返回 batch_id。"""
    if existing:
        db.execute(
            conn,
            """UPDATE import_batches
               SET status=%s, reject_reason=%s, file_total=%s, pdf_total=%s, parsed_total=%s
               WHERE id=%s""",
            (status, reason, info["file_total"], info["pdf_total"], info["parsed_total"],
             existing["id"]),
        )
        return existing["id"]

    db.execute(
        conn,
        """INSERT INTO import_batches
           (batch_label, fingerprint, file_total, pdf_total, parsed_total, status, reject_reason)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (label, fingerprint, info["file_total"], info["pdf_total"],
         info["parsed_total"], status, reason),
    )
    return conn.insert_id()


def _unique_order_no(conn, label: str) -> str:
    """订单号默认用批次标签；若已被占用则追加指纹短码。"""
    exists = db.query_one(conn, "SELECT 1 AS x FROM orders WHERE order_no = %s", (label,))
    if not exists:
        return label
    return f"{label}-{hashlib.md5(label.encode()).hexdigest()[:6]}"
