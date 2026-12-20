"""Offline import of a SIMP v2 database into a new directory."""

import argparse
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from economy import configure
from fs import State, Store, append, day, read, sync

TABLES = {
    "users": "id nickname lvl balance reputation status",
    "log_message": "id user_id channel_id message_id chars words repeated_words image created_at",
    "log_mention": "id user_id channel_id message_id target_id created_at",
    "log_voice": "id user_id channel_id joined_at left_at duration",
    "heartbeat": "uid seen",
    "minutes": "t uid channel state",
    "details": "mid media reply deleted",
    "reactions": "mid uid emoji",
    "teams": "uid name",
    "events": "id name host expires",
    "attendance": "event uid t",
    "cycles": "start finish report sent",
    "ledger": "start uid messages voice bonus rent team",
    "titles": "start title uid value",
    "settings": "id minutes",
    "adjustments": "id uid actor amount reason original created",
}


def export(src, d):
    def select(table):
        return src.execute(
            f"SELECT {TABLES[table].replace(' ', ',')} FROM {table} ORDER BY 1"
        )

    s = State()
    for uid, name, lvl, balance, rep, status in select("users"):
        d.upsert_user(uid, name)
        s.accounts[uid] = (balance, lvl, rep, status)
    for uid, name in select("teams"):
        d.set_team(uid, name)
    for _, minutes in select("settings"):
        configure(d, minutes)
    details = {
        mid: (media, reply, deleted) for mid, media, reply, deleted in select("details")
    }
    for i, uid, ch, mid, chars, words, repeated, image, t in select("log_message"):
        media, reply, deleted = details.get(mid, (None, None, 0))
        d.log_message(
            uid,
            ch,
            mid,
            chars,
            words,
            repeated,
            media=media,
            reply=reply,
            created_at=t,
            image=image,
            record_id=i,
        )
        if deleted:
            d.delete(mid)
    for i, uid, ch, mid, target, t in select("log_mention"):
        d.log_mention(uid, ch, mid, target, created_at=t, record_id=i)
    for i, uid, ch, t, left, duration in select("log_voice"):
        if left is None:
            d.start_voice_session(uid, ch, t, record_id=i)
        else:
            append(d.user(uid) / "voice" / day(t), (t, left, ch, duration, i))
    for uid, t in select("heartbeat"):
        d.heartbeat(uid, t)
    for row in select("minutes"):
        d.sample(*row)
    for row in select("reactions"):
        d.react(*row, importing=True)
    for eid, name, host, expires in select("events"):
        d.event(name, host, expires, eid=eid)
    for eid, uid, t in select("attendance"):
        if not d.attend(eid, uid, t, None, importing=True):
            raise ValueError(f"Invalid attendance for event {eid}")
    for t, end, report, sent in select("cycles"):
        if end <= t:
            raise ValueError("Invalid cycle duration")
        s.cycles[t] = (end, report)
        if sent:
            d.mark_sent(t)
    if s.cycles and sum(r is None for _, r in s.cycles.values()) != 1:
        raise ValueError("Expected one open cycle")
    s.ledger = list(select("ledger"))
    s.titles = list(select("titles"))
    s.adjustments = list(select("adjustments"))
    d.publish(s)


def verify(src, d):
    """Compare decoded rows, including IDs and nullable fields, after reopening."""
    s = d.state

    def users():
        for uid, name in d.names.items():
            balance, lvl, rep, status = s.accounts[uid]
            yield uid, name, lvl, balance, rep, status

    def teams():
        for path in (d.root / "usr").glob("*/team"):
            yield int(path.parent.name), read(path)

    def details():
        for mid, media, reply, deleted in src.execute(
            "SELECT mid,media,reply,deleted FROM details"
        ):
            yield mid, *d.messages[mid][9:], int(mid in d.deleted)

    minutes = read(d.root / "etc/cycle")
    actual = {
        "users": users(),
        "teams": teams(),
        "settings": [] if minutes is None else [(1, int(minutes))],
        "log_message": (m[:9] for m in d.messages.values()),
        "log_mention": d.mentions.values(),
        "details": details(),
        "reactions": d.reactions,
        "heartbeat": d.heartbeats.items(),
        "minutes": ((*k, *v) for k, v in d.minutes.items()),
        "log_voice": d.voice.values(),
        "events": ((i, *v) for i, v in d.events.items()),
        "attendance": ((*k, t) for k, t in d.attendance.items()),
        "cycles": (
            (t, end, report, int(t in d.sent)) for t, (end, report) in s.cycles.items()
        ),
        "ledger": s.ledger,
        "titles": s.titles,
        "adjustments": s.adjustments,
    }
    counts = {}
    for table, fields in TABLES.items():
        expected = set(src.execute(f"SELECT {fields.replace(' ', ',')} FROM {table}"))
        if set(actual[table]) != expected:
            raise ValueError(f"Verification failed for {table}")
        counts[table] = len(expected)
    return counts


def migrate(source, destination):
    source = Path(source).resolve(strict=True)
    dest = Path(destination).absolute()
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
        src.execute("BEGIN")
        if src.execute("PRAGMA user_version").fetchone() != (2,):
            raise ValueError("Expected SIMP schema v2")
        if (
            src.execute("PRAGMA integrity_check").fetchone() != ("ok",)
            or src.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("Source integrity check failed")
        with tempfile.TemporaryDirectory(
            dir=dest.parent, prefix=".simp-migration-"
        ) as temp:
            stage = Path(temp) / "store"
            with closing(Store(stage)) as d:
                export(src, d)
            with closing(Store(stage)) as d:
                counts = verify(src, d)
            for directory, _, _ in os.walk(stage, topdown=False):
                sync(Path(directory))
            if os.path.lexists(dest):
                raise FileExistsError(dest)
            stage.rename(dest)
            sync(dest.parent)
            return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("destination")
    args = parser.parse_args()
    for table, n in migrate(args.source, args.destination).items():
        print(f"{table}\t{n}")
