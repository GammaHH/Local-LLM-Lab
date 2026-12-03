@echo off
rem Launched by Windows Task Scheduler. Sets only what the watcher needs.
set BRIDGE_PLUGIN_ROOT=C:\Users\Owner\.claude\plugins\cache\agent-bridge\agent-bridge\0.33.1
set NODE_BIN=C:\Program Files\nodejs\node.exe
set WSL_DISTRO=Ubuntu-24.04
cd /d "D:\Local-LLM-Lab"
"C:\Users\Owner\AppData\Local\Programs\Python\Python311\python.exe" -I "D:\Local-LLM-Lab\scripts\relay_watch.py" >> "D:\Local-LLM-Lab\reports\relay-watch-run.log" 2>&1
