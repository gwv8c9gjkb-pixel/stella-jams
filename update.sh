#!/bin/bash
# Updates the Stella Jams song splitter on Maiden from the Stella Jams website.
set -e
cd ~/stella-split
for f in server.py chords.py player.html install.sh; do curl -fsSL "https://gwv8c9gjkb-pixel.github.io/stella-jams/$f" -o "$f.new" && mv "$f.new" "$f"; done
venv/bin/pip install -q numpy
systemctl --user restart stella-split
echo "Song mode updated."
