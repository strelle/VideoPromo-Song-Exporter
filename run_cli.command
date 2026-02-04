#!/bin/zsh
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="python3"
if [ -x "/opt/homebrew/bin/python3.12" ]; then
  PYTHON_BIN="/opt/homebrew/bin/python3.12"
elif [ -x "/opt/homebrew/opt/python@3.12/libexec/bin/python" ]; then
  PYTHON_BIN="/opt/homebrew/opt/python@3.12/libexec/bin/python"
elif [ -x "/opt/homebrew/opt/python@3.12/bin/python3" ]; then
  PYTHON_BIN="/opt/homebrew/opt/python@3.12/bin/python3"
fi

recreate_venv=false
if [ -d ".venv" ]; then
  VENV_VER=$(./.venv/bin/python - <<'PY'
import sys
print(f"{sys.version_info[0]}.{sys.version_info[1]}")
PY
  )
  BASE_VER=$($PYTHON_BIN - <<'PY'
import sys
print(f"{sys.version_info[0]}.{sys.version_info[1]}")
PY
  )
  if [ "$VENV_VER" != "$BASE_VER" ]; then
    recreate_venv=true
  fi
fi

if [ ! -d ".venv" ] || [ "$recreate_venv" = true ]; then
  rm -rf .venv
  "$PYTHON_BIN" -m venv .venv
  source .venv/bin/activate
  pip install -r requirements.txt
else
  source .venv/bin/activate
fi

VENV_PY="./.venv/bin/python"

"$VENV_PY" cli.py \
  --playbacks "/Users/strelle/Desktop/Proben Extractor/Trainingsmaterial/Playbacks Neu 2026" \
  --video "/Users/strelle/Desktop/Proben Extractor/Trainingsmaterial/Videos" \
  --output "/Users/strelle/Desktop/Proben Extractor/Final Clips"
