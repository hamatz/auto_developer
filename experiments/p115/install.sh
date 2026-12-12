#!/bin/bash
# Phase 115: 受付の試しのプラグインを ~/.gemini/config/plugins/auto-developer-intake-p115 に入れる。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.gemini/config/plugins/auto-developer-intake-p115"
if [ -e "$DEST" ]; then
  OLD="$HOME/.gemini/auto-developer-intake-p115.old.$(date +%Y%m%d%H%M%S)"
  mv "$DEST" "$OLD" && echo "moved the old one to: $OLD"
fi
mkdir -p "$(dirname "$DEST")"
cp -R "$HERE/auto-developer-intake-p115" "$DEST"
find "$DEST" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
[ -d "$HOME/.gemini/config/plugins/auto-developer-next" ] || echo "WARNING: auto-developer-next is not installed (python3 ~/Documents/develop/auto_developer/scripts/build_plugin.py --install --name auto-developer-next)"
echo "installed: $DEST"
