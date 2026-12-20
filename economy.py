from settings import option
from collections import Counter
from sqlite3 import Connection

WEEK = 604800


def settle(
    db: Connection, now: int, rent: int = 10, *, close: int | None = None
) -> None:
    """Start on installation. Close elapsed cycles atomically."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        duration = length(db)
        db.execute(
            """INSERT INTO cycles(start,finish)
            SELECT ?,? WHERE NOT EXISTS(SELECT 1 FROM cycles)""",
            (now, now + duration),
        )
        while True:
            start, end = db.execute(
                "SELECT start,finish FROM cycles WHERE report IS NULL"
            ).fetchone()
            if close is not None:
                if start != close or not start < now < end:
                    raise ValueError("Ciclo inválido ou vencido.")
                end = now
                db.execute(
                    "UPDATE cycles SET finish=? WHERE start=?", (end, start)
                )
                close = None
            if now < end:
                return
            report = score(db, start, end, rent)
            if option(db, "punicao"):
                db.execute(
                    """INSERT INTO penalties SELECT ?,id FROM users
                    WHERE balance<=0 AND status IN ('active','debt')""",
                    (start,),
                )
            db.execute(
                "UPDATE cycles SET report=? WHERE start=?", (report, start)
            )
            db.execute(
                "INSERT INTO cycles(start,finish) VALUES (?,?)",
                (end, end + duration),
            )


def score(db: Connection, start: int, end: int, rent: int) -> str:
    longest: Counter[int] = Counter()
    messages: Counter[int] = Counter()
    minutes: Counter[int] = Counter()
    points: Counter[int] = Counter()
    voice: Counter[int] = Counter()
    bonus: Counter[int] = Counter()
    daily: Counter[tuple[int, int]] = Counter()
    last: dict[int, int] = {}
    for uid, t, words, repeated, media, chars in db.execute(
        """
        SELECT user_id,created_at,words,repeated_words,media,chars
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
        if value:
            messages[uid] += 1
            longest[uid] = max(longest[uid], chars)
        points[uid] += value
        daily[key] += value
        last[uid] = t
    for uid, count in db.execute(
        """
        SELECT uid,count(*) FROM minutes WHERE t>=? AND t<?
        AND state='social' GROUP BY uid,t/86400""",
        (start, end),
    ):
        minutes[uid] += count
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
    for title, counts in [
        ("Tagarela", messages),
        ("Dormiu?", minutes),
        ("Exposed", longest),
        ("Participante", bonus),
        ("MVP", totals),
    ]:
        if totals:
            winner = max(totals, key=lambda u: counts[u])
            if counts[winner]:
                result = counts[winner]
                db.execute(
                    "INSERT INTO titles VALUES(?,?,?,?)",
                    (start, title, winner, result),
                )
                lines.append(f"{title} <@{winner}> ({result})")
    for name, value in groups.most_common(5):
        lines.append(f"Equipe {name} • {value}")
    return "\n".join(lines)


def length(db: Connection) -> int:
    row = db.execute("SELECT minutes FROM settings WHERE id=1").fetchone()
    return row[0] * 60 if row else WEEK


def current(db: Connection) -> tuple[int, int]:
    row = db.execute(
        "SELECT start,finish FROM cycles WHERE report IS NULL"
    ).fetchone()
    if not row:
        raise ValueError("Aguarde o primeiro ciclo.")
    return row[0], row[1]


def simulate(db: Connection, now: int, rent: int) -> str:
    if not 0 <= rent <= 1000000000:
        raise ValueError("Aluguel inválido.")
    start, end = current(db)
    db.execute("SAVEPOINT preview")
    try:
        report = score(db, start, min(now, end), rent)
        players, gross, debt = db.execute(
            """
            SELECT count(*),coalesce(sum(messages+voice+bonus),0),
            coalesce(sum(balance<0),0) FROM ledger JOIN users ON uid=id
            WHERE start=?""",
            (start,),
        ).fetchone()
        return (
            f"Prévia • {players} jogadores • {gross} pontos • "
            f"{debt} em dívida\n{report}"
        )
    finally:
        db.execute("ROLLBACK TO preview")
        db.execute("RELEASE preview")


def adjust(
    db: Connection,
    actor: int,
    uid: int,
    amount: int,
    reason: str,
    original: int | None = None,
) -> str:
    with db:
        db.execute("BEGIN IMMEDIATE")
        if original is not None:
            row = db.execute(
                """SELECT uid,-amount FROM adjustments
                WHERE id=? AND original IS NULL AND NOT EXISTS
                (SELECT 1 FROM adjustments WHERE original=?)""",
                (original, original),
            ).fetchone()
            if not row:
                raise ValueError("Ajuste inválido ou já estornado.")
            uid, amount = row
        if not reason.strip() or not 0 < abs(amount) <= 1000000000:
            raise ValueError("Informe motivo e valor válido.")
        updated = db.execute(
            """UPDATE users SET balance=balance+?,
          status=CASE WHEN status IN ('inactive','frozen') THEN status
          WHEN balance+?<0 THEN 'debt' ELSE 'active' END
          WHERE id=? RETURNING balance""",
            (amount, amount, uid),
        ).fetchone()
        if not updated:
            raise ValueError("Usuário desconhecido.")
        aid = db.execute(
            """INSERT INTO adjustments
            (uid,actor,amount,reason,original) VALUES(?,?,?,?,?)""",
            (uid, actor, amount, reason, original),
        ).lastrowid
        return f"Ajuste #{aid} • <@{uid}> {amount:+} • saldo {updated[0]}"
