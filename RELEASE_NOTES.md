# CCIL-AI Release Notes

## v0.2.0-alpha (2026-12-03 • Active Development Branch)
- **Unified Session Hub (`session_hub.py`)**: Deduplicated multi-team session tracking in SQLite (`uac.db`), weekly per-bot/per-team telemetry, and `/close` command.
- **4-Format Session Export**: Instant Telegram Reader HTML view, PDF, Markdown, and JSON archives + inline Telegram chat cleanup (`ses:clean`).
- **Action-First Intent Router**: Eliminated false-positive menu triggers on long operational prompts.
- **Tehran 3-Hour Cycle Alignment**: Synchronized `cycle_tracker.py` to Saturday 20:02 Asia/Tehran (`56` weekly windows).
- **4-Repo Automated SWP Topology**:
  - `h4st0r2/ccil-ai-p` (Private Core & Defaults)
  - `h4st0r2/ccil-ai` (Public Releases)
  - `h4st0r3/ccil-mmory` (Private Personal Memory, Skills & Personas)
  - `h4st0r3/ccil-history-{YEAR}` (Dynamic Auto-Provisioned Yearly Archive)

## v0.1.0-beta (Baseline)
- Modular UAC / DAV / SWP architecture, MCP Token Vault (`mcpv1..N`), 9Router multi-proxy combos, and dual-mode Forge + `codr0` supervision.
