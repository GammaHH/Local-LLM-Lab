#!/bin/sh
for c in python python3 python3.12; do
  p=$(command -v "$c" 2>/dev/null)
  if [ -n "$p" ]; then printf '  %-12s %s (%s)\n' "$c" "$p" "$("$c" --version 2>&1)"; 
  else printf '  %-12s MISSING\n' "$c"; fi
done
echo "python-is-python3 pkg: $(dpkg -l python-is-python3 2>/dev/null | awk '/^ii/{print "installed"}' || echo 'not installed')"
