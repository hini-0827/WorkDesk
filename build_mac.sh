#!/bin/bash
# WorkDesk - macOS 실행(./build_mac.sh run) 또는 앱 빌드(./build_mac.sh)
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt
if [ "$1" = "run" ]; then
  exec .venv/bin/python main.py
fi
.venv/bin/python -m pip install -q pyinstaller
.venv/bin/python -m unittest discover -s tests -q
.venv/bin/python -m PyInstaller --noconfirm --clean --windowed --name WorkDesk --collect-all playwright main.py
echo "완료: dist/WorkDesk.app"
