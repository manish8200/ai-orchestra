#!/usr/bin/env bash
# PreToolUse hook. Plugin hooks see every tool call in every session, so anything that is not
# about an Orchestra agent returns at once without starting Python.
IFS= read -r -d '' input || true
case $input in
  *orchestra-*) ;;
  *) exit 0 ;;
esac
# on Windows the plugin root may arrive with backslashes
scripts=${0//\\//}
scripts=${scripts%/*}/../skills/orchestra/scripts
. "$scripts/_python.sh"
if [ -z "$ORCHESTRA_PY" ]; then
  # fail closed for Orchestra agents only
  if [[ $input =~ \"agent_type\"[[:space:]]*:[[:space:]]*\"([^\"]*:)?orchestra- ]]; then
    echo "Orchestra guard: Python 3.10+ not found (install it or set ORCHESTRA_PYTHON); Orchestra agent tools are blocked" >&2
    exit 2
  fi
  exit 0
fi
printf '%s' "$input" | "$ORCHESTRA_PY" -I "$scripts/guard.py"
