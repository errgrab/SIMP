"""Owner-only control FIFO. Commands run serially on the bot's event loop."""

import asyncio
import logging
import os
import time

from economy import adjust, length, rent_value, settle
from fs import write

log = logging.getLogger(__name__)


async def execute(db, command, sync_members):
    match command.split(maxsplit=3):
        case ["sync"]:
            await sync_members()
        case ["reload"]:
            length(db)
            rent_value(db)
            db.refresh_status()
        case ["settle"]:
            settle(db, int(time.time()) // 60 * 60, rent_value(db))
        case ["adjust", uid, amount, reason]:
            # Discord snowflakes are positive. Reserve actor zero for local operations.
            return adjust(db, 0, int(uid), int(amount), reason)
        case _:
            raise ValueError(
                "Expected sync, reload, settle or adjust UID AMOUNT REASON"
            )
    return "ok"


async def serve(db, sync_members):
    path = db.root / "run/ctl"
    if path.is_fifo():
        path.unlink()
    os.mkfifo(path, 0o600)
    fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    loop = asyncio.get_running_loop()
    ready = asyncio.Event()
    pending = b""
    try:
        while True:
            loop.add_reader(fd, ready.set)
            await ready.wait()
            loop.remove_reader(fd)
            ready.clear()
            pending += os.read(fd, 4096)
            while b"\n" in pending:
                raw, pending = pending.split(b"\n", 1)
                try:
                    result = await execute(db, raw.decode(), sync_members)
                except Exception as exc:
                    log.exception("Local command failed")
                    result = f"error: {exc}"
                write(db.root / "run/result", result)
            if len(pending) > 4096:
                raise ValueError("Oversized control command")
    finally:
        loop.remove_reader(fd)
        os.close(fd)
        path.unlink(missing_ok=True)
