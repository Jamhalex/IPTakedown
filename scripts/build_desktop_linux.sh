#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
VENV_DIR=".venv-desktop"
if [ ! -d "$VENV_DIR" ]; then
  python3 -m venv "$VENV_DIR"
fi
source "$VENV_DIR/bin/activate"
pip install --upgrade pip
pip install -r requirements-desktop.txt
pyinstaller --distpath dist/IPTakedownDesktop --workpath build/pyinstaller packaging/pyinstaller_linux.spec
echo "Desktop build located at dist/IPTakedownDesktop"
