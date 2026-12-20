"""Single-writer POSIX storage. Only the economy needs multi-file commits."""

import fcntl
import logging
import os
import re
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path


def sync(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write((str(value) + "\n").encode())
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
            sync(path.parent)
        finally:
            tmp.unlink(missing_ok=True)


def read(path, default=None):
    try:
        return path.read_bytes().decode().removesuffix("\n")
    except FileNotFoundError:
        return default


def encode(value):
    if value is None:
        return r"\N"
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def decode(value, kind):
    if value == r"\N":
        return None
    if kind == "i":
        return int(value)
    return re.sub(
        r"\\([\\tnr])",
        lambda m: {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}[m[1]],
        value,
    )


def line(row):
    return "\t".join(map(encode, row)) + "\n"


def rows(path, kinds, *, journal=False):
    with path.open("rb+") if journal else path.open("rb") as f:
        while raw := f.readline():
            if journal and not raw.endswith(b"\n"):
                # A partial final append must never merge with the next record.
                f.truncate(f.tell() - len(raw))
                break
            yield tuple(
                decode(v, k)
                for v, k in zip(
                    raw.decode().removesuffix("\n").split("\t"), kinds, strict=True
                )
            )


def append(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as f:
        f.write(line(row).encode())
        f.flush()
        os.fsync(f.fileno())
    sync(path.parent)


def day(t):
    return datetime.fromtimestamp(t, UTC).strftime("%Y%m%d")


@dataclass
class State:
    accounts: dict = field(
        default_factory=dict
    )  # uid -> balance, level, reputation, status
    cycles: dict = field(default_factory=dict)  # start -> finish, report
    ledger: list = field(default_factory=list)
    titles: list = field(default_factory=list)
    adjustments: list = field(default_factory=list)

    def copy(self):
        return State(
            self.accounts.copy(),
            self.cycles.copy(),
            self.ledger.copy(),
            self.titles.copy(),
            self.adjustments.copy(),
        )


class Store:
    def __init__(self, root):
        self.root = Path(root).absolute()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = (self.root / ".lock").open("a")
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.load()
            self.refresh_status()
        except BaseException:
            self.close()
            raise

    def close(self):
        self.lock.close()

    def load(self):
        r = self.root
        self.ec = r / "economy"
        for sub in (
            "usr",
            "log",
            "events",
            "run/voice",
            "run/heartbeat",
            "etc",
            "economy/commits",
        ):
            (r / sub).mkdir(parents=True, exist_ok=True)
        self.state = State()
        cur = self.ec / "current"
        if cur.is_symlink():
            p = cur.resolve(strict=True)
            s = self.state
            s.accounts = {uid: tuple(a) for uid, *a in rows(p / "accounts", "iiiis")}
            s.cycles = {
                t: (end, report) for t, end, report in rows(p / "cycles", "iis")
            }
            s.ledger = list(rows(p / "ledger", "iiiiiis"))
            s.titles = list(rows(p / "titles", "isii"))
            s.adjustments = list(rows(p / "adjustments", "iiiisii"))
        elif cur.exists() or (self.ec / "initialized").exists():
            raise ValueError("Missing economy/current. Check backup before continuing.")
        if not cur.is_symlink():
            self.publish(self.state)
        if not (self.ec / "initialized").exists():
            write(self.ec / "initialized", 1)
        self.sent = {int(p.name) for p in (r / "log/delivery").glob("[0-9]*")}
        self.names = {}
        self.messages = {}
        self.mentions = {}
        self.voice = {}
        self.minutes = {}
        self.reactions = set()
        self.deleted = set()
        self.heartbeats = {
            int(p.name): int(read(p)) for p in (r / "run/heartbeat").glob("[0-9]*")
        }
        for user in (r / "usr").glob("[0-9]*"):
            uid = int(user.name)
            if (user / "name").exists() or (user / "registered").exists():
                self.names[uid] = read(user / "name")
            for row in self.logs(user / "messages", "iiiiiiiisi"):
                t, mid, ch, chars, words, repeat, image, i, media, reply = row
                self.messages[mid] = (
                    i,
                    uid,
                    ch,
                    mid,
                    chars,
                    words,
                    repeat,
                    image,
                    t,
                    media,
                    reply,
                )
            for t, mid, ch, target, i in self.logs(user / "mentions", "iiiii"):
                self.mentions[mid, target] = (i, uid, ch, mid, target, t)
            for joined, left, ch, duration, i in self.logs(user / "voice", "iiiii"):
                self.voice[i] = (i, uid, ch, joined, left, duration)
        for p in (r / "run/voice").glob("[0-9]*"):
            i, uid, ch, joined = next(rows(p, "iiii"))
            if i in self.voice:
                p.unlink()
            else:
                self.voice[i] = (i, uid, ch, joined, None, None)
        self.next_voice = max(self.voice, default=0) + 1
        self.next_msg = max((v[0] for v in self.messages.values()), default=0) + 1
        self.next_mention = max((v[0] for v in self.mentions.values()), default=0) + 1
        for t, uid, ch, state in self.logs(r / "log/minutes", "iiis"):
            self.minutes[t, uid] = (ch, state)
        for t, mid in self.logs(r / "log/deleted", "ii"):
            self.deleted.add(mid)
        for add, mid, uid, emoji in self.logs(r / "log/reactions", "iiis"):
            (self.reactions.add if add else self.reactions.discard)((mid, uid, emoji))
        self.events = {}
        self.attendance = {}
        for p in (r / "events").glob("[0-9]*"):
            eid = int(p.name)
            self.events[eid] = (
                read(p / "name"),
                int(read(p / "host")),
                int(read(p / "expires")),
            )
            for a in (p / "attendance").glob("[0-9]*"):
                self.attendance[eid, int(a.name)] = int(read(a))

    @staticmethod
    def logs(directory, kinds):
        for p in sorted(directory.glob("[0-9]*")):
            yield from rows(p, kinds, journal=True)

    def publish(self, s):
        """Build an unreachable snapshot, then publish with one rename."""
        p = Path(tempfile.mkdtemp(dir=self.ec / "commits"))

        def save(name, data):
            with (p / name).open("xb") as f:
                for row in data:
                    f.write(line(row).encode())
                f.flush()
                os.fsync(f.fileno())

        save("accounts", ((uid, *a) for uid, a in s.accounts.items()))
        save("cycles", ((t, *c) for t, c in s.cycles.items()))
        save("ledger", s.ledger)
        save("titles", s.titles)
        save("adjustments", s.adjustments)
        sync(p)
        sync(p.parent)
        tmp = self.ec / ".next"
        tmp.unlink(missing_ok=True)
        tmp.symlink_to(p.relative_to(self.ec))
        os.replace(tmp, self.ec / "current")
        previous = self.state
        self.state = s
        sync(self.ec)
        for uid, a in s.accounts.items():
            if previous.accounts.get(uid) != a:
                self.status(uid)

    def status(self, uid):
        # A derived view must never turn a committed adjustment into an error.
        try:
            balance, lvl, rep, state = self.account(uid)
            path = self.user(uid) / "status"
            text = f"id\t{uid}\nlevel\t{lvl}\nbalance\t{balance}\nreputation\t{rep}\nstate\t{state}"
            if read(path) != text:
                write(path, text)
        except (OSError, UnicodeError):
            logging.exception("Cannot refresh status for %s", uid)

    def refresh_status(self):
        for uid in self.names:
            self.status(uid)

    def user(self, uid):
        return self.root / "usr" / str(int(uid))

    def upsert_user(self, id, nickname):
        if id in self.names and self.names[id] == nickname:
            return
        p = self.user(id)
        if nickname is None:
            write(p / "registered", id)
            (p / "name").unlink(missing_ok=True)
        else:
            write(p / "name", nickname)
        new = id not in self.names
        self.names[id] = nickname
        if new:
            self.status(id)

    update_nickname = upsert_user

    def team(self, uid):
        return read(self.user(uid) / "team")

    def set_team(self, uid, name):
        path = self.user(uid) / "team"
        if name is None:
            path.unlink(missing_ok=True)
        else:
            write(path, name)

    def account(self, uid):
        if uid not in self.names:
            raise ValueError("Usuário desconhecido.")
        return self.state.accounts.get(uid, (0, 0, 0, "active"))

    def get_user(self, id):
        if id in self.names:
            balance, _, rep, status = self.account(id)
            return id, self.names[id], balance, rep, status

    def top(self, index, limit):
        return sorted(
            (self.get_user(i) for i in self.names), key=lambda r: (-r[index], r[0])
        )[:limit]

    def top_balance(self, limit):
        return self.top(2, limit)

    def top_reputation(self, limit):
        return self.top(3, limit)

    def change(self, uid, index, value):
        a = list(self.account(uid))
        a[index] = value
        s = self.state.copy()
        s.accounts[uid] = tuple(a)
        self.publish(s)

    def set_balance(self, id, balance):
        self.change(id, 0, balance)

    def set_reputation(self, id, reputation):
        self.change(id, 2, reputation)

    def add_balance(self, id, delta):
        self.set_balance(id, self.account(id)[0] + delta)

    def add_reputation(self, id, delta):
        self.set_reputation(id, self.account(id)[2] + delta)

    def set_status(self, id, status):
        if status not in ("active", "inactive", "debt", "frozen"):
            raise ValueError(status)
        self.change(id, 3, status)

    def log_message(
        self,
        user_id,
        channel_id,
        message_id,
        chars,
        words,
        repeated_words,
        *,
        media=None,
        reply=None,
        created_at=None,
        image=None,
        record_id=None,
    ):
        if message_id in self.messages:
            return
        self.account(user_id)
        t = int(time.time()) if created_at is None else created_at
        i = self.next_msg if record_id is None else record_id
        if image is None:
            image = int("image" in (media or ""))
        append(
            self.user(user_id) / "messages" / day(t),
            (
                t,
                message_id,
                channel_id,
                chars,
                words,
                repeated_words,
                image,
                i,
                media,
                reply,
            ),
        )
        self.messages[message_id] = (
            i,
            user_id,
            channel_id,
            message_id,
            chars,
            words,
            repeated_words,
            image,
            t,
            media,
            reply,
        )
        self.next_msg = max(self.next_msg, i + 1)

    def delete(self, mid):
        if mid in self.messages and mid not in self.deleted:
            t = int(time.time())
            append(self.root / "log/deleted" / day(t), (t, mid))
            self.deleted.add(mid)

    def react(self, mid, uid, emoji, add=True, *, importing=False):
        key = mid, uid, emoji
        if (key in self.reactions) == add:
            return
        if (
            add
            and not importing
            and (mid not in self.messages or self.messages[mid][1] == uid)
        ):
            return
        append(self.root / "log/reactions" / day(time.time()), (int(add), *key))
        (self.reactions.add if add else self.reactions.discard)(key)

    def message_count_since(self, user_id, since):
        return (sum(m[1] == user_id and m[8] >= since for m in self.messages.values()),)

    def word_stats_for_user(self, user_id):
        counts = Counter()
        for m in self.messages.values():
            if m[1] == user_id:
                for i in (4, 5, 6):
                    counts[i] += m[i]
        return counts[4], counts[5], counts[6]

    def activity_by_channel(self, user_id):
        return Counter(
            m[2] for m in self.messages.values() if m[1] == user_id
        ).most_common()

    def log_mention(
        self,
        user_id,
        channel_id,
        message_id,
        target_id,
        *,
        created_at=None,
        record_id=None,
    ):
        if (message_id, target_id) in self.mentions:
            return
        self.account(user_id)
        self.account(target_id)
        t = int(time.time()) if created_at is None else created_at
        i = self.next_mention if record_id is None else record_id
        append(
            self.user(user_id) / "mentions" / day(t),
            (t, message_id, channel_id, target_id, i),
        )
        self.mentions[message_id, target_id] = (
            i,
            user_id,
            channel_id,
            message_id,
            target_id,
            t,
        )
        self.next_mention = max(self.next_mention, i + 1)

    def most_mentioned_by(self, user_id):
        c = Counter(m[4] for m in self.mentions.values() if m[1] == user_id)
        return c.most_common(1)[0] if c else None

    def mentions_received(self, user_id):
        return (sum(m[4] == user_id for m in self.mentions.values()),)

    def heartbeat(self, uid, t):
        write(self.root / "run/heartbeat" / str(int(uid)), t)
        self.heartbeats[uid] = t

    def sample(self, t, uid, ch, state):
        if (t, uid) not in self.minutes:
            append(self.root / "log/minutes" / day(t), (t, uid, ch, state))
            self.minutes[t, uid] = (ch, state)

    def open_voice_sessions(self):
        return [v[:4] for v in self.voice.values() if v[4] is None]

    def start_voice_session(self, user_id, channel_id, joined_at, *, record_id=None):
        self.account(user_id)
        path = self.root / "run/voice" / str(int(user_id))
        if path.exists():
            raise ValueError("Already connected")
        i = self.next_voice if record_id is None else record_id
        row = (i, user_id, channel_id, joined_at)
        write(path, line(row).rstrip("\n"))
        self.voice[i] = (*row, None, None)
        self.next_voice = max(i + 1, self.next_voice)
        return i

    def end_voice_session(self, id, left_at):
        i, uid, ch, t, left, _ = self.voice[id]
        if left is not None:
            return
        if left_at < t:
            raise ValueError("Negative duration")
        append(self.user(uid) / "voice" / day(t), (t, left_at, ch, left_at - t, i))
        self.voice[i] = (i, uid, ch, t, left_at, left_at - t)
        (self.root / "run/voice" / str(uid)).unlink()

    def total_voice_time(self, user_id):
        return (
            sum(
                v[5] if v[5] is not None else int(time.time()) - v[3]
                for v in self.voice.values()
                if v[1] == user_id
            ),
        )

    def event(self, name, host, expires, *, eid=None):
        if eid is None:
            eid = max(self.events, default=0) + 1
        base = self.root / "events"
        tmp = Path(tempfile.mkdtemp(prefix=".event", dir=base))
        write(tmp / "name", name)
        write(tmp / "host", host)
        write(tmp / "expires", expires)
        tmp.rename(base / str(int(eid)))
        sync(base)
        self.events[eid] = (name, host, expires)
        return eid

    def attend(self, eid, uid, t, host, *, importing=False):
        if eid not in self.events or (eid, uid) in self.attendance:
            return False
        _, owner, expires = self.events[eid]
        if not importing and (owner != host or t >= expires or uid == host):
            return False
        write(self.root / "events" / str(int(eid)) / "attendance" / str(int(uid)), t)
        self.attendance[eid, uid] = t
        return True

    def reports(self):
        return [
            (t, report)
            for t, (_, report) in sorted(self.state.cycles.items(), reverse=True)
            if report is not None
        ]

    def mark_sent(self, t):
        write(self.root / "log/delivery" / str(int(t)), 1)
        self.sent.add(t)
