#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
if ! "$PY" -c "import fastapi,uvicorn,fitz,docx,multipart" >/dev/null 2>&1; then
  echo "[MindWeaver] 首次运行，正在安装 requirements.txt ..."
  "$PY" -m pip install -r requirements.txt
fi
echo "[MindWeaver] 启动服务，浏览器访问 http://127.0.0.1:8000"
"$PY" -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
