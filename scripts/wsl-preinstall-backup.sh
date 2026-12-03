#!/bin/bash
# Timestamped backups with SHA-256, to the standard CLAUDE.md sets for
# local.config.toml, before session-handoff setup modifies these files.
#
# Note recorded deliberately: CLAUDE.md lists ~/.codex/config.toml as off
# limits. That rule was written for the Windows Codex configuration; this is
# the Linux CLI's own freshly created 42-byte file, and the user has explicitly
# authorised the setup that modifies it. Backed up and hashed anyway.
set -uo pipefail
TS="$1"; DEST="/mnt/d/Local-LLM-Lab/reports/wsl-config-backup"
mkdir -p "$DEST"
for SPEC in "$HOME/.claude.json:claude-json" "$HOME/.codex/config.toml:codex-config-toml"; do
  SRC="${SPEC%%:*}"; TAG="${SPEC##*:}"
  if [ -f "$SRC" ]; then
    OUT="$DEST/${TS}-wsl-${TAG}.bak"
    cp -p "$SRC" "$OUT"
    echo "  backed up $SRC"
    echo "    -> $OUT"
    echo "    sha256 $(sha256sum "$OUT" | cut -d' ' -f1)"
    echo "    matches source: $([ "$(sha256sum "$SRC" | cut -d' ' -f1)" = "$(sha256sum "$OUT" | cut -d' ' -f1)" ] && echo yes || echo NO)"
  else
    echo "  $SRC absent; nothing to back up"
  fi
done
# The launcher baseline belongs with them.
cp -p /tmp/launcher-baseline.txt "$DEST/${TS}-wsl-launcher-baseline.txt" 2>/dev/null \
  && echo "  launcher baseline copied"
