# S.I.M.P. (Server Incentive & Metrics Platform)

This is a Discord bot that turns server activity into a lightweight social economy: points, rent, leaderboards, and cycles built on top of raw activity logs (messages, mentions, voice time, etc).

## Run a single server

Use Python 3.12 on Linux with a local POSIX filesystem. Install py-cord
2.8.1. Enable Server Members and Message Content intents and invite the
bot with application commands. Run all commands from the repository root.

**Existing installation** — stop the old bot first. Keep it stopped during
the backup and import. Use fresh paths for both the backup and destination.

```sh
umask 077
sqlite3 simp.db ".backup 'simp-backup.db'"
python migrate.py simp-backup.db simp
python main.py
```

The importer accepts SIMP schema v2, opens its source read-only, checks
integrity, stages the output beside the destination and compares all 16
tables with the reopened store. It prints row counts and refuses an existing
destination. Older schemas need the previous release's v2 upgrade first.
No SQLite CLI is needed if you already have a consistent v2 backup.
If migration fails, keep the original DB and review the error. To roll back,
stop this bot and run the old revision with the original DB. Activity since
cutover stays in the filesystem and will not transfer back automatically.

**Fresh installation** — run `python main.py`. If `simp.db` exists, startup
requires a migrated store. Keep the entire `simp/` tree private, including
`run/voice` and `run/heartbeat`. Back up the tree with the bot stopped and
preserve symbolic links. One process holds an exclusive lock for its lifetime.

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

## Inspect and control the running bot

```sh
cd simp
cat usr/100/status
cat economy/current/accounts
tail log/minutes/20261220
cat run/status
printf 'sync\n' > run/ctl
cat run/result
```

Replace the example ID and UTC date with existing entries. The owner-only
FIFO accepts one newline-terminated command per write after Discord is ready.
`run/result` contains the last completed response, which may arrive later.
`sync` fetches member names. `reload` validates settings and rebuilds status
views. `settle` processes elapsed cycles only. `adjust UID AMOUNT REASON`
immediately changes a balance and records local actor 0. Only trusted service
operators should have access. Use `/estornar` to reverse an adjustment.

- `etc/guild` binds the directory to the configured guild. `RENT` seeds
  `etc/rent` on first run. Edit this file to change subsequent charges.
  `etc/cycle` holds the next duration in minutes. Missing means 10080.
- `usr/ID/` contains name, optional team and derived status. Daily messages
  store time, message ID, channel, chars, words, repeated words, image flag,
  record ID, media and reply ID. Mentions store time, message ID, channel,
  target and record ID. Closed voice rows store join, leave, channel,
  duration and record ID. `log/` holds minutes, deletions, reaction changes
  and report delivery markers. `events/ID/attendance/UID` contains a timestamp.
- Records use UTF-8 TSV with `\N` for null and escaped backslashes, tabs,
  carriage returns and newlines. Leave journals and snapshots unchanged.
  Startup replays journals and discards an incomplete trailing append.
- `economy/current` points to an immutable snapshot with accounts, cycles
  (including reports), ledger, titles and adjustments. Each change writes
  the full economy history before switching the link. Old snapshots remain
  on disk. Resolve the link once to read multiple files consistently.
- Sized for a small guild. Activity history is indexed in memory on startup.
  Disk usage grows with snapshots and logs. Writes are synchronous and can
  delay Discord events on slow storage. Monitor memory and free space.
  Separate activity records and Discord sends are outside the snapshot.

## Check locally

Run python -m unittest -v from the repository root. Tests use temporary
directories and a v2 SQLite fixture. No Discord credentials are needed.

## Managing cycles

These commands require Administrator permission. Replies are private.

- /ciclo shows the active ID and dates. Set minutos (1 to 525600) to
  change subsequent cycles. The filesystem retains the setting across restarts.
  The default is 10080 minutes. For a test server try 15 and close the
  initial cycle after at least one minute. Short cycles charge rent more
  often and reset scoring caps, so consider RENT=0 for testing.
- /simular scores a private copy through the last complete minute. Try aluguel 0 and 10 to compare points, rent and resulting debtor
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
