import os
from pathlib import Path


def _load_env(path: str = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env()

DISCORD_TOKEN = os.environ["DISCORD_TOKEN"]
GUILD_ID = int(os.environ["GUILD_ID"])

REPORT_CHANNEL = int(os.getenv("REPORT_CHANNEL", "0"))
RENT = max(0, int(os.getenv("RENT", "10")))
EXCLUDED = {
    int(x) for x in os.getenv("EXCLUDED_CHANNELS", "").split(",") if x.strip()
}
