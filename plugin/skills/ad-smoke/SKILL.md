---
name: ad-smoke
description: >-
  Checks the Auto Developer plugin runtime, bundled `auto_developer` package (`gate_sha256`),
  workspace readiness, API key location (never prints keys), Anthropic API reachability, and
  guard hook log. Use when the user asks to run `ad-smoke` or verify the plugin setup.
---

# ad-smoke

1. From the user's workspace root, run this skill's diagnostic script with `python3` (path relative to this skill's directory):
   `python3 scripts/smoke.py`
2. Do NOT open, read, print, or copy any `.env` file or API key yourself. The script only reports where a key was found.
3. Do NOT modify any file in the workspace.
4. Report the JSON output concisely in the user's language:
   - Python (`python`, `python_ok`), Git (`git`), and platform
   - Bundled runtime (`bundled_auto_dev.importable`, `version`, `gate_sha256`), `plugin_installed`, and `plugin_writable`
   - Workspace readiness (`workspace_ready`)
   - `api_key_found_in` (if empty, recommend adding `ANTHROPIC_API_KEY=...` to `~/.config/auto-developer/.env`) and `workspace_env_gitignored` (warn if `false`)
   - `anthropic_api` reachability and `hook_log_last_lines`
