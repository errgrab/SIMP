import re
from sqlite3 import Connection


def option(db: Connection, key: str, default: int = 0) -> int:
    row = db.execute(
        "SELECT value FROM options WHERE key=?", (key,)
    ).fetchone()
    return row[0] if row else default


def save(db: Connection, key: str, value: int) -> None:
    with db:
        db.execute("REPLACE INTO options VALUES(?,?)", (key, value))


def duration(raw: str) -> int:
    text = raw.lower().strip()
    if text.isdecimal():
        text += "m"
    total = 0
    while text:
        match = re.match(r"(\d+)\s*(minutos?|min|m|horas?|h|dias?|d)\s*", text)
        if not match:
            raise ValueError("Use 2 dias 3h 30min ou 90m.")
        number, unit = match.groups()
        total += int(number) * {"m": 1, "h": 60, "d": 1440}[unit[0]]
        text = text[match.end():]
    if not 1 <= total <= 525600:
        raise ValueError("Use entre 1 minuto e 365 dias.")
    return total


def reminder(db: Connection, now: int) -> tuple[int, str] | None:
    lead = option(db, "aviso", 1440)
    row = db.execute("""SELECT start,finish FROM cycles WHERE report IS NULL
        AND start NOT IN (SELECT start FROM reminders)""").fetchone()
    if row and 0 < row[1] - now <= lead * 60:
        return row[0], f"O ciclo termina <t:{row[1]}:R> (<t:{row[1]}:F>)."
    return None
