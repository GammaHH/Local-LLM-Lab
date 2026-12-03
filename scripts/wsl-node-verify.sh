#!/bin/sh
# Read-only: confirm the nvm-installed node works. Changes nothing.
NVM_DIR="$HOME/.nvm"
echo "versions present:"
ls -1 "$NVM_DIR/versions/node" 2>/dev/null | sed 's/^/  /'
NODEBIN=$(ls -d "$NVM_DIR"/versions/node/*/bin 2>/dev/null | tail -1)
echo "node bin dir: ${NODEBIN:-NONE}"
[ -z "${NODEBIN:-}" ] && exit 1
echo "node:        $("$NODEBIN/node" --version 2>&1)"
echo "npm:         $("$NODEBIN/npm" --version 2>&1)"
echo "npm prefix:  $("$NODEBIN/npm" config get prefix 2>&1)"
echo "sourcing nvm.sh works: $( . "$NVM_DIR/nvm.sh" >/dev/null 2>&1 && command -v node >/dev/null 2>&1 && echo yes || echo no )"
