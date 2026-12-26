#!/bin/bash
# Every test script, with a made-up household (tests/config.json) and its own data folder: nothing of yours is touched.
# Usage: tests/run.sh [name ...]     e.g. tests/run.sh test_agenda test_welcome_home
# Some tests need the real services (Ollama, Navidrome, Filebrowser, a search key) and run only when named: see LIVE.
LIVE=" test_intent test_files test_nav_search "
cd "$(dirname "$0")/../taskd" || exit 1
export KARU_CONFIG="${KARU_CONFIG:-$PWD/../tests/config.json}" FACES_SKIP_LIVE=1 YTBROWSE_SKIP_LIVE=1
PY="${PYTHON:-../venv/bin/python}"; [ -x "$PY" ] || PY=python3; export PY
mkdir -p /tmp/karu-test-data; [ -f /tmp/karu-test-data/token ] || echo OWNERTOKEN > /tmp/karu-test-data/token

one() {
  n=$(basename "$1" .py)
  case $1 in automations/*) cmd="-m automations.tests.$n"; n="automations/$n";; *) cmd=$1;; esac
  if out=$(timeout 300 "$PY" $cmd 2>&1); then echo "ok    $n"
  else echo "FAIL  $n"$'\n'"$(grep -E '^ *(FAIL|[A-Za-z.]*Error:)' <<<"$out" | head -6 | sed 's/^/        /')"; return 1; fi
}
export -f one

list=()
for t in test_*.py automations/tests/test_*.py; do
  n=$(basename "$t" .py)
  if [ $# -gt 0 ]; then [[ " $* " == *" $n "* ]] && list+=("$t")
  elif [[ $t != automations/* && $LIVE == *" $n "* ]]; then echo "skip  $n (needs real services)"
  else list+=("$t"); fi
done
printf '%s\n' "${list[@]}" | xargs -P "$(nproc)" -I{} bash -c 'one {}'
