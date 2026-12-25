#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
echo "[MindWeaver] 启动服务，浏览器访问 http://127.0.0.1:8000"
python3 -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
