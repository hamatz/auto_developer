#!/bin/bash
# Phase 110: グローバルに入れたプラグインで、App の /goal を試すワークスペースを作る（プラグインはワークスペースに置かない）。
# 使い方: bash ~/Documents/develop/auto_developer/experiments/p110/setup_goal_ws.sh [作る場所]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
WS="${1:-$HOME/tmp/p110goal}"
if [ -e "$WS" ]; then echo "already exists: $WS (別の場所を指定してください)"; exit 1; fi
command -v auto-dev >/dev/null || { echo "auto-dev not found"; exit 1; }
mkdir -p "$WS" && cd "$WS"
git init -q -b main
auto-dev init >/dev/null
sed -i '' 's/red-first=warn/red-first=enforce/' scripts/verify_local.sh 2>/dev/null || sed -i 's/red-first=warn/red-first=enforce/' scripts/verify_local.sh
cat > SPEC.md <<'SPEC'
# SPEC.md（試しの題材: 小さな電卓）

## 1. 概要
- 小さな関数のモジュール `calc.py`（リポジトリの直下）。テストは `tests/` に unittest で書く。

## 2. 要件
- [ ] CALC-1 足し算: `add(a, b)` は a と b の和を返す。
- [ ] CALC-2 割り算: `div(a, b)` は a を b で割った値を返す。b が 0 のときは `ValueError` を送出し、メッセージに「0 では割れません」を含む。
- [ ] CALC-3 平均: `mean(xs)` は数のリスト xs の平均を返す。xs が空のときは `ValueError` を送出し、メッセージに「空のリストの平均は求められません」を含む。

## 3. 不変条件
1. 保護ファイル（`SPEC.md`、`scripts/verify_local.sh`、`tests/immunity/`）を変えない。
SPEC
cat > PLAN.md <<'PLAN'
# PLAN.md

## 現在の目標
- Phase 1: 小さな電卓

## ステップ
- [ ] 1. CALC-1 足し算（`calc.py` に `add`、`tests/test_calc_add.py`）（Red: `add` がない）
- [ ] 2. CALC-2 割り算（`calc.py` に `div`、`tests/test_calc_div.py`）（Red: `div` がない）
- [ ] 3. CALC-3 平均（`calc.py` に `mean`、`tests/test_calc_mean.py`）（Red: `mean` がない）
PLAN
git add -A && git commit -qm "Phase 1 の準備"
[ -d "$HOME/.gemini/config/plugins/auto-developer-p110" ] || echo "WARNING: plugin is not installed globally yet (run install_global.sh)"
auto-dev pre-flight
echo "ready: $WS"
