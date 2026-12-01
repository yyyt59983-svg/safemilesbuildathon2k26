@ECHO OFF
echo Starting SafeMiles backend + frontend...
start "SafeMiles API" cmd /k "cd /d %~dp0backend && .venv\Scripts\uvicorn.exe app.main:app --reload --port 8000 --host 127.0.0.1"
timeout /t 2 /nobreak >nul
start "SafeMiles UI" cmd /k "cd /d %~dp0frontend && npm run dev -- --host 127.0.0.1"
echo.
echo API  http://127.0.0.1:8000/docs
echo App  http://127.0.0.1:5173
