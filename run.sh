#!/usr/bin/env bash
# 一键启动：安装依赖并执行 CLI
set -e
cd "$(dirname "$0")"
python3 -m pip install -q -r requirements.txt
python3 -m src.cli "$@"
