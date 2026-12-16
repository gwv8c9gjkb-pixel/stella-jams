#!/bin/bash
# Installs the Stella Jams song splitter on Maiden (Ubuntu). Safe to run again.
set -e
cd "$(dirname "$0")"
DIR="$PWD"
if ! command -v ffmpeg >/dev/null || ! python3 -c "import venv,ensurepip" 2>/dev/null; then
  echo "Installing ffmpeg and python3-venv (asks for your password once)..."
  sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv
fi
[ -d venv ] || python3 -m venv venv
venv/bin/pip install -q -U pip
if command -v nvidia-smi >/dev/null; then
  venv/bin/pip install -q torch torchaudio
else
  venv/bin/pip install -q torch torchaudio --index-url https://download.pytorch.org/whl/cpu
fi
venv/bin/pip install -q demucs torchcodec numpy
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/stella-split.service <<UNIT
[Unit]
Description=Stella Jams song splitter
[Service]
ExecStart=$DIR/venv/bin/python $DIR/server.py
WorkingDirectory=$DIR
Restart=always
[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now stella-split
systemctl --user restart stella-split
echo "Ready: http://$(hostname -I | awk '{print $1}'):8765  (or http://$(hostname).local:8765)"
