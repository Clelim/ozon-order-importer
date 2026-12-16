# -*- coding: utf-8 -*-
"""全局配置：路径与数据库连接参数。

所有敏感参数优先从环境变量读取，未设置时使用本地演示默认值。
生产环境请通过 .env / 系统环境变量注入，不要把真实密码提交到仓库。
"""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    """读取项目根目录 .env（KEY=VALUE），不覆盖已存在的系统环境变量。"""
    env_file = PROJECT_ROOT / ".env"
    if not env_file.is_file():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()
INBOX_DIR = Path(os.getenv("OZON_INBOX", PROJECT_ROOT / "samples" / "inbox"))
ARCHIVE_DIR = Path(os.getenv("OZON_ARCHIVE", PROJECT_ROOT / "samples" / "archive"))
OUTPUT_DIR = Path(os.getenv("OZON_OUTPUT", PROJECT_ROOT / "output"))

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "ozon_app"),
    "password": os.getenv("DB_PASSWORD", "change_me"),
    "database": os.getenv("DB_NAME", "ozon_import"),
    "charset": "utf8mb4",
}

# 单个商品行允许的最大数量，超过视为解析到价格/功率等干扰数字
MAX_LINE_QTY = 200

# 必须齐全的三份 PDF 类型
REQUIRED_KINDS = ("拣货单", "根据商品", "标签")
