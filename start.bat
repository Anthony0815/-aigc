@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem ============================================
rem 默认离线模式，可直接演示。
rem 本机联调：把地址和密钥写进 secret.local.bat
rem （该文件不要打包、不要上传，提交前删除即可）
rem ============================================
set "LLM_BASE_URL="
set "LLM_API_KEY="
set "LLM_MODEL=qwen2.5-7b-instruct"
rem 可选：视觉模型（如昇腾上的 Qwen2.5-VL），不填则用本地色感识图
set "LLM_VL_BASE_URL="
set "LLM_VL_API_KEY="
set "LLM_VL_MODEL=qwen2.5-vl-72b-instruct"
if exist "%~dp0secret.local.bat" call "%~dp0secret.local.bat"

rem 可选运行参数：start.bat 8080 或 start.bat 0.0.0.0 8080
set "GUANYU_HOST=127.0.0.1"
set "GUANYU_PORT=8765"
if not "%~1"=="" set "GUANYU_PORT=%~1"
if not "%~2"=="" (
  set "GUANYU_HOST=%~1"
  set "GUANYU_PORT=%~2"
)

py -3 app.py --host "%GUANYU_HOST%" --port "%GUANYU_PORT%"
pause
