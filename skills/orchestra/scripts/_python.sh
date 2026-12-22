# Sourced by the Orchestra launchers. Finds a Python 3.10+ interpreter: ORCHESTRA_PYTHON first,
# then python3, then python. On Windows `python3` is often the Microsoft Store stub, which fails the check.
ORCHESTRA_PY=
for _c in "${ORCHESTRA_PYTHON:-}" python3 python; do
  if [ -n "$_c" ] && "$_c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
    ORCHESTRA_PY=$_c
    break
  fi
done

orchestra_run() {
  if [ -z "$ORCHESTRA_PY" ]; then
    echo '{"error": "Python 3.10+ not found; install it or set ORCHESTRA_PYTHON"}' >&2
    exit 127
  fi
  exec "$ORCHESTRA_PY" -I "${BASH_SOURCE[0]%/*}/orchestra_cli.py" --tool "$@"
}
