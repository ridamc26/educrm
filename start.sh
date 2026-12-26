#!/bin/sh
# Starts EduCRM on Linux or macOS. The first run sets it up, which takes about a minute.
cd "$(dirname "$0")" || exit 1
for py in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c "import sys; sys.exit(sys.version_info < (3, 10))"; then found=$py; break; fi
done
if [ -z "$found" ]; then
  echo "EduCRM needs Python 3.10 or newer. Get it from https://www.python.org/downloads/"
  exit 1
fi
[ -x .venv/bin/python ] || { echo "Setting up EduCRM. This happens once."; "$found" -m venv .venv || exit 1; }
.venv/bin/python -c "import starlette, uvicorn, cryptography" 2>/dev/null || .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt || {
  echo "Set-up did not finish. Check the internet connection and run this again."; exit 1; }
exec .venv/bin/python -m educrm serve --open "$@"
