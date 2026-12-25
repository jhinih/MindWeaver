#!/usr/bin/env bash
# MindWeaver 一键部署：安装依赖 → 构建前端 → 启动服务
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 -m pip install -r requirements.txt
if command -v npm >/dev/null 2>&1; then
  cd frontend
  npm install --no-audit --no-fund
  npm run build
  cd "$ROOT"
fi
echo "[MindWeaver] 启动：http://127.0.0.1:8000"
python3 -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
