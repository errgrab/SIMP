# S.I.M.P. (Server Incentive & Metrics Platform)

This is a Discord bot that turns server activity into a lightweight social economy: points, rent, leaderboards, and cycles built on top of raw activity logs (messages, mentions, voice time, etc).

## Run a single server

Use Python 3.12 and SQLite 3.38+. Install py-cord 2.8.1. Enable Server Members
and Message Content intents in Discord and invite with application commands.
Run python main.py from this directory. Back up simp.db with SQLite's backup
command before upgrading. Startup adds tables and indexes, closes duplicate
open sessions at zero duration and sets user_version to 2.

Set DISCORD_TOKEN and GUILD_ID in .env. Optional settings include RENT
(default 10), REPORT_CHANNEL (text channel ID, disabled by default) and
EXCLUDED_CHANNELS (comma-separated exact message and voice channel IDs).
Exclude threads separately. Grant send permission for reports. Enabling
reports publishes pending cycles too. A crash after sending can repeat a
report, but settlement is transactional.

## Cycle scoring

The first ready tick starts a seven-day cycle. Earlier history stays in
the activity logs. Use /perfil for your last five earning cycles and
/ranking for the latest report. Each earning cycle adds one level. The first
unlocks a badge and waives rent. Subsequent earning cycles subtract RENT.
Negative balances enter debt and recover automatically at zero. Inactive
and frozen accounts skip settlement. There is no charge for idle cycles.

- Three distinct whitespace-separated words or any attachment earn one point.
  Attachments or 40 distinct words earn one extra. Cooldown is 60 seconds.
  The cap is 30 points per UTC day within a cycle.
- Every ten shared non-AFK voice samples earn one point, capped at 12 per
  UTC day within a cycle. Samples run once a minute. Solo and AFK samples
  are separate. Reconnection closes old sessions at the last heartbeat
  and starts fresh. Outages can undercount time.
- /equipe joins or creates a named group. Use sair to leave. Membership at
  settlement determines the group score for the whole cycle.
- /evento creates a 24-hour event. Its host needs Manage Events to award
  /presenca to other members. Up to three distinct events per cycle earn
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

## Managing cycles

These commands require Administrator permission. Replies are private.

- /ciclo shows the active ID and dates. Set minutos (1 to 525600) to
  change subsequent cycles. SQLite retains the setting across restarts.
  The default is 10080 minutes. For a test server try 15 and close the
  initial cycle after at least one minute. Short cycles charge rent more
  often and reset scoring caps, so consider RENT=0 for testing.
- /simular runs settlement through the last complete minute and rolls it
  back. Try aluguel 0 and 10 to compare points, rent and resulting debtor
  counts for earning players. It does not forecast future activity.
- /fechar confirmar_id ends the specified active cycle at the current minute
  boundary, applies normal rent and rewards, then starts the next cycle.
  This is a real settlement. The reporting task posts it on its next tick.
- /ajustar membro valor motivo adds a signed amount to an existing balance.
  /historico membro shows the last ten manual adjustments and their IDs.
  /estornar ajuste motivo compensates one manual adjustment once. It does
  not undo a cycle. Manual entries are separate from earned points.

## Titles

Everyone can use /titulos for the latest completed cycle. Set anterior to
1 for the previous cycle, 2 for the one before, and so on. Existing reports
are preserved without retroactive titles. New reports award Tagarela for
scoring message count, Exposed for longest scoring message in characters,
Dormiu? for social voice minutes, Participante for event points and MVP
for gross earnings. Only earners qualify. Zero scores are skipped and
the lowest Discord ID breaks ties. Titles are historical awards, not roles.
