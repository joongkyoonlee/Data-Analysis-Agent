@echo off
chcp 65001 > nul
set PYTHONUTF8=1
cd /d "%~dp0"
echo [1/2] Checking Python libraries...
python -c "import flask, pandas, openpyxl, docx, pptx" 2> nul
if errorlevel 1 (
    echo Installing required libraries - first run only...
    python -m pip install -r requirements.txt
)
echo [2/2] Starting server... browser will open http://localhost:5001
echo To stop: press Ctrl + C in this window
python app.py
pause