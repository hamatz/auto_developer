#!/bin/sh
# Phase 109: records that a PostToolUse hook fired. Reads the payload from stdin
# and keeps only the tool name and time (not the payload itself).
LOG="${TMPDIR:-/tmp}/auto_developer_p109_hooks.log"
payload=$(cat)
tool=$(printf '%s' "$payload" | python3 -c 'import json,sys
try:
    d=json.load(sys.stdin); tc=d.get("toolCall") or {}
    print(tc.get("name") or tc.get("toolName") or d.get("toolName") or "?")
except Exception:
    print("?")' 2>/dev/null)
printf '%s\tPostToolUse\t%s\n' "$(date '+%Y-%m-%dT%H:%M:%S%z')" "$tool" >> "$LOG"
echo '{}'
