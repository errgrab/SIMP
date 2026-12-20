import logging

from bot import bot, close_all_voice_sessions, db
from config import DISCORD_TOKEN

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] (%(name)s): %(message)s",
)

log = logging.getLogger("main")


if __name__ == "__main__":
    import os

    from fs import write

    write(db.root / "run/pid", os.getpid())
    try:
        bot.run(DISCORD_TOKEN)
    finally:
        try:
            close_all_voice_sessions()
        finally:
            (db.root / "run/pid").unlink(missing_ok=True)
            db.close()
