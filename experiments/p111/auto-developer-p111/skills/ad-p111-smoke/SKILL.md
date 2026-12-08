---
name: ad-p111-smoke
description: >-
  Phase 111 trial of Auto Developer. Checks that this plugin's skill and script run in the
  Antigravity App, where the Claude API key is found (never shows the key), whether the
  Anthropic API is reachable, and whether the plugin's PostToolUse hook has fired. Use when the
  user asks to run ad-p111-smoke or to test the Auto Developer trial plugin.
---

# ad-p111-smoke

1. From the user's workspace root, run this skill's script with Python 3
   (the path is relative to this skill's directory):
   `python3 scripts/smoke.py`
2. Do not open, print, or copy any `.env` file or API key yourself. The script reports only
   where a key was found.
3. Report to the user **in Japanese**, briefly:
   - `auto_dev`, `auto_dev_version`, `auto_dev_has_land` (if false or null, the installed auto-dev is older than Phase 111: stop and tell the user),
   - whether the script ran (Python version and `python_ok`, `git`, platform),
   - `plugin_installed` (global or not), `plugin_writable_by_user`, and `plugin_sha256`,
   - `api_key_found_in` (if empty, tell the user to create `~/.config/auto-developer/.env`
     containing one line `ANTHROPIC_API_KEY=...`; recommend this location over the workspace `.env`),
   - `workspace_env_gitignored` if it is `false` (a warning),
   - `anthropic_api`,
   - `hook_log_last_lines`: if not empty, the plugin's PostToolUse hook fires in this surface;
     if empty, say so (run the skill once more, since the hook writes after a tool call).
4. Do not change any file in the workspace.
