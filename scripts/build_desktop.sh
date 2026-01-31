#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DESKTOP_DIR="${ROOT_DIR}/desktop/tauri"
BACKEND_DIST="${ROOT_DIR}/dist"

mkdir -p "${BACKEND_DIST}"

echo "Building backend sidecar with PyInstaller..."
python3 -m PyInstaller \
  --onefile \
  --name sergio_boot \
  --distpath "${BACKEND_DIST}" \
  "${ROOT_DIR}/ui/desktop_boot.py"

echo "Copying sidecar into Tauri project..."
mkdir -p "${DESKTOP_DIR}/src-tauri"
cp "${BACKEND_DIST}/sergio_boot" "${DESKTOP_DIR}/src-tauri/sergio_boot"

echo "Building Tauri desktop app..."
cd "${DESKTOP_DIR}"
cargo tauri build

echo "Done. Desktop app artifacts are in desktop/tauri/src-tauri/target/release/bundle"
