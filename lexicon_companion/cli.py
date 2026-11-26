"""``lexicon-companion`` command: start the app."""

from __future__ import annotations

import argparse
import os
import socket
import sys
from pathlib import Path

from . import __version__


def load_env_file(path: Path = Path(".env")) -> None:
    """Read KEY=VALUE lines from .env without overriding real environment variables."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def lan_address() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # TEST-NET address: nothing is sent
            return s.getsockname()[0]
    except OSError:
        return None


def reset_link(argv: list[str]) -> None:
    """lexicon-companion reset-link USERNAME: a password-reset link, for a locked-out admin."""
    from .accounts import Accounts

    if len(argv) != 1:
        raise SystemExit("usage: lexicon-companion reset-link USERNAME")
    accounts = Accounts(Path(os.environ.get("LEXICON_DATA_DIR", "data")) / "accounts.sqlite")
    user = next((u for u in accounts.list() if u["username"].lower() == argv[0].lower()), None)
    if not user:
        raise SystemExit(f"No account called {argv[0]!r}.")
    print(f"Open: https://YOUR-ADDRESS/#/reset/{accounts.new_invite(None, 'reset', user['id'])}  (works once, 7 days)")


def main(argv: list[str] | None = None) -> None:
    load_env_file()
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["reset-link"]:
        return reset_link(argv[1:])
    p = argparse.ArgumentParser(prog="lexicon-companion", description="Run the lexicon-companion app.")
    p.add_argument("--host", default=os.environ.get("LEXICON_HOST", "127.0.0.1"),
                   help="address to listen on; 0.0.0.0 lets your phone on the same network connect")
    p.add_argument("--port", type=int, default=int(os.environ.get("LEXICON_PORT", "8000")))
    p.add_argument("--data-dir", default=os.environ.get("LEXICON_DATA_DIR", "data"),
                   help="folder for the database (default: ./data)")
    p.add_argument("--dictionary", default=os.environ.get("LEXICON_DICTIONARY", "free"),
                   help="'free' (Free Dictionary API), 'off', or 'fixture:PATH'")
    p.add_argument("--hindi-dictionary", default=os.environ.get("LEXICON_HINDI_DICTIONARY", "wiktionary"),
                   help="meanings for Hindi books: 'wiktionary', 'off', or 'fixture:PATH'")
    p.add_argument("--version", action="version", version=f"lexicon-companion {__version__}")
    args = p.parse_args(argv)

    import uvicorn

    from .accounts import Accounts
    from .api import create_app
    from .covers import Covers

    password = os.environ.get("LEXICON_PASSWORD") or None
    covers = Covers(Path(args.data_dir) / "covers", os.environ.get("LEXICON_COVERS", "openlibrary"))
    accounts = Accounts(Path(args.data_dir) / "accounts.sqlite", setup_code=password)
    app = create_app(None, args.dictionary, accounts=accounts, covers=covers,
                     hindi_dictionary="off" if args.dictionary == "off" else args.hindi_dictionary)
    # flush: the addresses must show at once even when output goes to a log file
    print(f"lexicon-companion {__version__}", flush=True)
    print(f"  data:       {Path(args.data_dir).resolve()}")
    print(f"  dictionary: {args.dictionary}")
    print(f"  accounts:   {accounts.count()} (sign-up by invite; first account is the admin"
          f"{', needs the setup code' if password else ''})")
    print(f"  open:       http://localhost:{args.port}")
    if args.host in ("0.0.0.0", "::"):
        ip = lan_address()
        if ip:
            print(f"  phone:      http://{ip}:{args.port}  (same Wi-Fi; see README for HTTPS)")
    sys.stdout.flush()
    # proxy_headers: behind a hosting provider's HTTPS proxy, cookies are marked Secure.
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning",
                proxy_headers=True, forwarded_allow_ips="*")


if __name__ == "__main__":
    main()
