#!/bin/bash
# Phase 110: 試しのプラグインを、グローバルの置き場所（~/.gemini/config/plugins/）に入れる。
# 使い方: bash ~/Documents/develop/auto_developer/experiments/p110/install_global.sh [--replace]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/.gemini/config/plugins/auto-developer-p110"
if [ -e "$DEST" ]; then
  if [ "${1:-}" != "--replace" ]; then echo "already installed: $DEST（入れ直すときは --replace）"; exit 1; fi
  OLD="$HOME/.gemini/auto-developer-p110.old.$(date +%Y%m%d%H%M%S)"  # プラグインの置き場所の外へ退避する
  mv "$DEST" "$OLD" && echo "moved the old one to: $OLD"
fi
mkdir -p "$(dirname "$DEST")"
cp -R "$HERE/auto-developer-p110" "$DEST"
find "$DEST" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
echo "installed: $DEST"
ls -l "$DEST/scripts"
