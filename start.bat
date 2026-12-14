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

py app.py
pause
