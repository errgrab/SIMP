import time
from collections import Counter

from fs import read, write

WEEK = 604800


def length(db):
    minutes = int(read(db.root / "etc/cycle", WEEK // 60))
    if not 1 <= minutes <= 525600:
        raise ValueError("Use de 1 a 525600 minutos.")
    return minutes * 60


def configure(db, minutes):
    if not 1 <= minutes <= 525600:
        raise ValueError("Use de 1 a 525600 minutos.")
    write(db.root / "etc/cycle", minutes)


def current(db):
    for start, (finish, report) in db.state.cycles.items():
        if report is None:
            return start, finish
    raise ValueError("Aguarde o primeiro ciclo.")


def settle(db, now, rent=10, *, close=None):
    duration = length(db)
    if db.state.cycles:
        start, end = current(db)
        if close is None and now < end:
            return
    else:
        start, end = now, now + duration
    if close is not None:
        if start != close or not start < now < end:
            raise ValueError("Ciclo inválido ou vencido.")
        end = now
    s = db.state.copy()
    while now >= end:
        report = score(db, s, start, end, rent)
        s.cycles[start] = (end, report)
        start, end = end, end + duration
    s.cycles[start] = (end, None)
    db.publish(s)


def score(db, s, start, end, rent):
    """Apply one cycle to a private working copy. No writes to disk."""
    longest: Counter[int] = Counter()
    messages: Counter[int] = Counter()
    minutes: Counter[int] = Counter()
    points: Counter[int] = Counter()
    voice: Counter[int] = Counter()
    bonus: Counter[int] = Counter()
    daily: Counter[tuple[int, int]] = Counter()
    last: dict[int, int] = {}
    eligible = (
        m
        for m in db.messages.values()
        if start <= m[8] < end and m[3] not in db.deleted
    )
    for _, uid, _, _, chars, words, repeated, _, t, media, _ in sorted(
        eligible, key=lambda m: (m[8], m[3])
    ):
        key = uid, t // 86400
        if t - last.get(uid, -60) < 60 or (words - repeated < 3 and not media):
            continue
        value = min(30 - daily[key], 1 + int(bool(media) or words - repeated >= 40))
        if value:
            messages[uid] += 1
            longest[uid] = max(longest[uid], chars)
        points[uid] += value
        daily[key] += value
        last[uid] = t
    social = Counter(
        (uid, t // 86400)
        for (t, uid), (_, state) in db.minutes.items()
        if start <= t < end and state == "social"
    )
    for (uid, _), count in social.items():
        minutes[uid] += count
        voice[uid] += min(12, count // 10)
    attendees = Counter(
        uid for (_, uid), t in db.attendance.items() if start <= t < end
    )
    for uid, count in attendees.items():
        bonus[uid] = min(3, count) * 5
    groups: Counter[str] = Counter()
    totals: Counter[int] = Counter()
    collected = 0
    previous = {row[1] for row in s.ledger}
    for uid in sorted(points.keys() | voice.keys() | bonus.keys()):
        balance, lvl, rep, status = s.accounts.get(uid, db.account(uid))
        team = db.team(uid)
        earned = points[uid] + voice[uid] + bonus[uid]
        if not earned or status in ("inactive", "frozen"):
            continue
        fee = rent if uid in previous else 0
        new = balance + earned - fee
        s.ledger.append((start, uid, points[uid], voice[uid], bonus[uid], fee, team))
        s.accounts[uid] = (
            new,
            lvl + 1,
            rep + bonus[uid] // 5,
            "debt" if new < 0 else "active",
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
                s.titles.append((start, title, winner, result))
                lines.append(f"{title} <@{winner}> ({result})")
    for name, value in groups.most_common(5):
        lines.append(f"Equipe {name} • {value}")
    return "\n".join(lines)


def simulate(db, now, rent):
    if not 0 <= rent <= 1000000000:
        raise ValueError("Aluguel inválido.")
    start, end = current(db)
    s = db.state.copy()
    report = score(db, s, start, min(now, end), rent)
    earned = s.ledger[len(db.state.ledger) :]
    gross = sum(sum(row[2:5]) for row in earned)
    debt = sum(s.accounts[row[1]][0] < 0 for row in earned)
    return (
        f"Prévia • {len(earned)} jogadores • {gross} pontos • "
        f"{debt} em dívida\n{report}"
    )


def adjust(db, actor, uid, amount, reason, original=None):
    s = db.state.copy()
    if original is not None:
        row = next(
            (r for r in s.adjustments if r[0] == original and r[5] is None), None
        )
        if not row or any(r[5] == original for r in s.adjustments):
            raise ValueError("Ajuste inválido ou já estornado.")
        uid, amount = row[1], -row[3]
    if not reason.strip() or not 0 < abs(amount) <= 1000000000:
        raise ValueError("Informe motivo e valor válido.")
    balance, lvl, rep, status = db.account(uid)
    balance += amount
    if status not in ("frozen", "inactive"):
        status = "debt" if balance < 0 else "active"
    s.accounts[uid] = (balance, lvl, rep, status)
    aid = max((r[0] for r in s.adjustments), default=0) + 1
    s.adjustments.append((aid, uid, actor, amount, reason, original, int(time.time())))
    db.publish(s)
    return f"Ajuste #{aid} • <@{uid}> {amount:+} • saldo {balance}"


def rent_value(db):
    value = int(read(db.root / "etc/rent", 10))
    if not 0 <= value <= 1000000000:
        raise ValueError("Aluguel inválido.")
    return value
