@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [MindWeaver] 正在启动服务，浏览器访问 http://127.0.0.1:8000
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
