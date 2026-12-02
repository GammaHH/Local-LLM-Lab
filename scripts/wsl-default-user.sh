#!/bin/sh
# Read-only check of the WSL distro's user configuration.
#
# Resolves the item the 2026-12-03 WSL install session left BLOCKED: it ran as
# root under an unattended sandbox and could not confirm whether a normal Linux
# user exists. Creates nothing and changes nothing.

set -u

printf 'invokingUser=%s uid=%s\n' "$(id -un)" "$(id -u)"

printf 'humanUsers='
awk -F: '$3 >= 1000 && $3 < 65534 { printf "%s(uid=%s,shell=%s) ", $1, $3, $7 }' /etc/passwd
echo

printf 'wslConfDefaultUser=%s\n' "$(sed -n 's/^[[:space:]]*default[[:space:]]*=[[:space:]]*//p' /etc/wsl.conf 2>/dev/null | head -1)"
printf 'wslConfPresent=%s\n' "$([ -f /etc/wsl.conf ] && echo yes || echo no)"
printf 'sudoGroupMembers=%s\n' "$(getent group sudo | cut -d: -f4)"
printf 'passwdEntries=%s\n' "$(wc -l < /etc/passwd)"
