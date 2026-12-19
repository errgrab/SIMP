# S.I.M.P. (Server Incentive & Metrics Platform)

This is a Discord bot that turns server activity into a lightweight social economy: points, rent, leaderboards, and cycles built on top of raw activity logs (messages, mentions, voice time, etc).

## Run a single server

Use Python 3.12 and SQLite 3.38+. Install py-cord 2.8.1. Enable Server Members
and Message Content intents in Discord and invite with application commands.
Run python main.py from this directory. Back up simp.db with SQLite's backup
command before upgrading. Startup adds tables and indexes, closes duplicate
open sessions at zero duration and sets user_version to 1.

Set DISCORD_TOKEN and GUILD_ID in .env. Optional settings include RENT
(default 10), REPORT_CHANNEL (text channel ID, disabled by default) and
EXCLUDED_CHANNELS (comma-separated exact message and voice channel IDs).
Exclude threads separately. Grant send permission for reports. Enabling
reports publishes pending weeks too. A crash after sending can repeat a
report, but settlement is transactional.

## Weekly scoring

The first ready tick starts a seven-day cycle. Earlier history stays in
the activity logs. Use /perfil for your last five earning weeks and
/ranking for the latest report. Each earning week adds one level. The first
unlocks a badge and waives rent. Subsequent earning weeks subtract RENT.
Negative balances enter debt and recover automatically at zero. Inactive
and frozen accounts skip settlement. There is no charge for idle weeks.

- Three distinct whitespace-separated words or any attachment earn one point.
  Attachments or 40 distinct words earn one extra. Cooldown is 60 seconds.
  The cap is 30 points per UTC day within a cycle.
- Every ten shared non-AFK voice samples earn one point, capped at 12 per
  UTC day within a cycle. Samples run once a minute. Solo and AFK samples
  are separate. Reconnection closes old sessions at the last heartbeat
  and starts fresh. Outages can undercount time.
- /equipe joins or creates a named group. Use sair to leave. Membership at
  settlement determines the group score for the whole week.
- /evento creates a 24-hour event. Its host needs Manage Events to award
  /presenca to other members. Up to three distinct events per week earn
  five points and one reputation each.
- The five original debug commands require administrator access.

Activity metadata includes member and channel IDs, word counts, attachment
types, replies, mentions, reactions and voice samples. Message bodies are
not saved. Individual deletion events before settlement disqualify posts.
Edits and bulk deletions are not reconciled. Records persist until manually
removed. Inform members before enabling collection.

## Check locally

Install mypy and flake8 alongside py-cord. Run python -m unittest,
mypy --check-untyped-defs . and flake8 from the repository root.
