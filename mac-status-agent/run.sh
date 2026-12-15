#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"

if [ -n "${PYTHON:-}" ]; then
    exec "$PYTHON" -B -m agent
fi

for candidate in .venv/bin/python python3 /opt/anaconda3/bin/python; do
    if "$candidate" -c 'import sys, psutil; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        exec "$candidate" -B -m agent
    fi
done

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
exec .venv/bin/python -B -m agent
