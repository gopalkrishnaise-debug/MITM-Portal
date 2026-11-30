@echo off
REM Gives the portal a public https:// link using a free tunnel. Needs cloudflared OR ngrok installed (see HOSTING.md).
cd /d "%~dp0"
set TRUST_PROXY=1
start "MITM Portal server" cmd /k python app.py
timeout /t 3 >nul
where cloudflared >nul 2>nul && (cloudflared tunnel --url http://localhost:8000 & goto :eof)
where ngrok >nul 2>nul && (ngrok http 8000 & goto :eof)
echo.
echo Neither cloudflared nor ngrok was found. Install one (see HOSTING.md) and run this again.
pause
