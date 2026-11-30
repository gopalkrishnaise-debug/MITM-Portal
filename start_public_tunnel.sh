#!/bin/bash
# Public https:// link via a free tunnel (cloudflared or ngrok). See HOSTING.md.
cd "$(dirname "$0")"
export TRUST_PROXY=1
python3 app.py &
APP=$!; trap "kill $APP 2>/dev/null" EXIT; sleep 2
if command -v cloudflared >/dev/null; then cloudflared tunnel --url http://localhost:8000
elif command -v ngrok >/dev/null; then ngrok http 8000
else echo "Install cloudflared or ngrok first (see HOSTING.md)."; kill $APP; fi
