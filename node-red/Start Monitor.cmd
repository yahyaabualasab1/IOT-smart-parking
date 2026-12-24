@echo off
setlocal
cd /d "%~dp0"
where node.exe >nul 2>&1 || (echo Node.js is missing. & pause & exit /b 1)
node -e "fetch('http://127.0.0.1:1880/api/status',{signal:AbortSignal.timeout(1600)}).then(r=>r.json()).then(x=>process.exit(x.state&&x.bins?0:1)).catch(()=>process.exit(1))"
if not errorlevel 1 (
  start "" "http://127.0.0.1:1880/"
  exit /b 0
)
if not exist "node_modules\node-red\red.js" (echo See README.md and run npm ci. & pause & exit /b 1)
echo Starting P1 monitoring. Keep this window open. Press Ctrl+C to stop only Node-RED.
start "" /b node -e "let n=0;const timer=setInterval(async()=>{if(++n>35) process.exit(1);try{const d=await(await fetch('http://127.0.0.1:1880/api/status')).json();if(d.state&&d.bins){clearInterval(timer);require('child_process').execFile('explorer.exe',['http://127.0.0.1:1880/'])}}catch{}},1000)"
node node_modules\node-red\red.js --settings settings.js --userDir .runtime
if errorlevel 1 pause
