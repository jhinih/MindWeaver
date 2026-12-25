@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [MindWeaver] 检查运行依赖...
python -c "import fastapi,uvicorn,fitz,docx,multipart" >nul 2>&1
if errorlevel 1 (
  echo [MindWeaver] 首次运行，正在安装 requirements.txt ...
  python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  if errorlevel 1 (
    echo [MindWeaver] 安装未完成，请手动执行 python -m pip install -r requirements.txt
    pause
    exit /b 1
  )
)
echo [MindWeaver] 正在启动服务，浏览器访问 http://127.0.0.1:8000
python -m uvicorn backend.api:app --host 127.0.0.1 --port 8000
