from collections import Counter
from sqlite3 import Connection

WEEK = 604800


def settle(db: Connection, now: int, rent: int = 10) -> None:
    """Start on installation. Close elapsed weeks atomically."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            """INSERT INTO cycles(start,finish)
            SELECT ?,? WHERE NOT EXISTS(SELECT 1 FROM cycles)""",
            (now, now + WEEK),
        )
        while True:
            start, end = db.execute(
                "SELECT start,finish FROM cycles WHERE report IS NULL"
            ).fetchone()
            if now < end:
                return
            report = score(db, start, end, rent)
            db.execute(
                "UPDATE cycles SET report=? WHERE start=?", (report, start)
            )
            db.execute(
                "INSERT INTO cycles(start,finish) VALUES (?,?)",
                (end, end + WEEK),
            )


def score(db: Connection, start: int, end: int, rent: int) -> str:
    points: Counter[int] = Counter()
    voice: Counter[int] = Counter()
    bonus: Counter[int] = Counter()
    daily: Counter[tuple[int, int]] = Counter()
    last: dict[int, int] = {}
    for uid, t, words, repeated, media in db.execute(
        """
        SELECT user_id,created_at,words,repeated_words,media
        FROM log_message LEFT JOIN details ON mid=message_id
        WHERE created_at>=? AND created_at<? AND coalesce(deleted,0)=0
        ORDER BY created_at,message_id""",
        (start, end),
    ):
        key = uid, t // 86400
        if t - last.get(uid, -60) < 60 or (words - repeated < 3 and not media):
            continue
        value = min(
            30 - daily[key], 1 + int(bool(media) or words - repeated >= 40)
        )
        points[uid] += value
        daily[key] += value
        last[uid] = t
    for uid, count in db.execute(
        """
        SELECT uid,count(*) FROM minutes WHERE t>=? AND t<?
        AND state='social' GROUP BY uid,t/86400""",
        (start, end),
    ):
        voice[uid] += min(12, count // 10)
    for uid, count in db.execute(
        """
        SELECT uid,count(*) FROM attendance WHERE t>=? AND t<?
        GROUP BY uid""",
        (start, end),
    ):
        bonus[uid] = min(3, count) * 5
    groups: Counter[str] = Counter()
    totals: Counter[int] = Counter()
    collected = 0
    for uid in sorted(points.keys() | voice.keys() | bonus.keys()):
        balance, status, team = db.execute(
            """
            SELECT balance,status,name FROM users LEFT JOIN teams ON uid=id
            WHERE id=?""",
            (uid,),
        ).fetchone()
        earned = points[uid] + voice[uid] + bonus[uid]
        if not earned or status in ("inactive", "frozen"):
            continue
        fee = (
            rent
            if db.execute(
                "SELECT 1 FROM ledger WHERE uid=? LIMIT 1", (uid,)
            ).fetchone()
            else 0
        )
        new = balance + earned - fee
        db.execute(
            """INSERT INTO ledger VALUES(?,?,?,?,?,?,?)""",
            (start, uid, points[uid], voice[uid], bonus[uid], fee, team),
        )
        db.execute(
            """UPDATE users SET balance=?,status=?,lvl=lvl+1,
            reputation=reputation+? WHERE id=?""",
            (new, "debt" if new < 0 else "active", bonus[uid] // 5, uid),
        )
        totals[uid] = earned
        collected += fee
        if team:
            groups[team] += earned
    lines = [f"**SIMP • <t:{end}:d>**", f"Aluguel cobrado: {collected}"]
    for i, (uid, value) in enumerate(totals.most_common(10), 1):
        lines.append(f"{i}. <@{uid}> +{value}")
    for title, counts in [("Tagarela", points), ("Dormiu?", voice)]:
        if totals:
            winner = max(totals, key=lambda u: counts[u])
            if counts[winner]:
                lines.append(f"{title} <@{winner}>")
    for name, value in groups.most_common(5):
        lines.append(f"Equipe {name} • {value}")
    return "\n".join(lines)
