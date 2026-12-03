#!/bin/bash
cd "$(dirname "$0")" || exit 1
mkdir -p reports
printf '%s\n' '{"agent":"codex","ts":"2026-12-04T03:20:05","task_understood":"STAND-IN, not a model: this line proves the receipt plumbing only","next_step":"none"}' >> reports/relay-continuation-receipt.jsonl
echo "stand-in wrote a receipt; holding the session open"
sleep 900
