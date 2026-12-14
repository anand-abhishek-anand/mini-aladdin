"""Write .env.production with new random secrets (standard library only).

    py -3.12 scripts/make_production_env.py                           this computer: https://localhost
    python3 scripts/make_production_env.py --site invest.example.com  a server with its own domain

It never overwrites an existing file: the database keeps the passwords it was created with, so new
ones would lock the app out of its own data.
"""

from __future__ import annotations

import argparse
import os
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = """\
# Production settings, written by scripts/make_production_env.py. NEVER commit or send this file.
# Keep a copy in a password manager: it is not part of the backups.

# The address people type. A real domain gets a real certificate automatically.
SITE_ADDRESS={site}
# 127.0.0.1 = only this computer can open the site. 0.0.0.0 = everyone who can reach it.
BIND_ADDRESS={bind}
# How long browsers insist on HTTPS. 0 on localhost, one year on a real domain.
HSTS_SECONDS={hsts}

# Signs the login tokens. Changing it signs everybody out; nothing else is lost.
JWT_SECRET_KEY={jwt}

# The database administrator (backups, MLflow) and the app's own, less powerful user.
POSTGRES_USER=postgres
POSTGRES_PASSWORD={admin}
POSTGRES_DB=mini_aladdin
APP_DB_USER=aladdin_app
APP_DB_PASSWORD={app}

# Backups go here, every day. They are not encrypted.
BACKUP_DIR={backups}

# Optional: your Google Gemini key. Everyone who signs up shares its daily allowance.
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
ASSISTANT_DAILY_QUESTIONS_PER_USER=10
ASSISTANT_DAILY_QUESTIONS_TOTAL=100

LOG_LEVEL=INFO
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Write .env.production")
    parser.add_argument("--site", default="localhost", help="domain name, without https://")
    parser.add_argument("--backups", type=Path, default=Path.home() / "mini-aladdin-backups")
    parser.add_argument("--output", type=Path, default=ROOT / ".env.production")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*", args.site):
        parser.error("--site is a plain host name, such as invest.example.com")
    local = args.site == "localhost"
    folder = (args.backups / "production").resolve()
    text = TEMPLATE.format(
        site=args.site,
        bind="127.0.0.1" if local else "0.0.0.0",
        hsts=0 if local else 31_536_000,
        jwt=secrets.token_urlsafe(48),
        admin=secrets.token_urlsafe(24),
        app=secrets.token_urlsafe(24),
        backups=folder.as_posix(),
    )
    try:
        # "x" refuses an existing file; 0o600 lets only the owner read it (Linux).
        handle = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        print(f"{args.output} already exists and was not changed.", file=sys.stderr)
        return 1
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Wrote {args.output}\nBackups will go to {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
