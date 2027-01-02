"""All settings in one file: those of the station, of the club and of every user."""

import copy
import time

from . import __version__
from .club import UserConfig, folder

NEVER = ("guided", "remembered", "setup_code", "owner", "set", "rescued", "samevpn", "mfa", "acme")  # who has them could log in
ACCOUNT = ("salt", "iterations", "hash")
HERE = ("mfa", "ticket", "offer")  # the second step of a login never leaves this computer
SECRET = ("password", "key", "token")


def without_secrets(value):
    """Passwords, keys of accounts and what is stored of the passwords for EasyRIG."""
    if isinstance(value, dict):
        return {k: "" if k in SECRET and isinstance(v, str) else without_secrets(v) for k, v in value.items() if k not in ACCOUNT}
    if isinstance(value, list):
        return [without_secrets(v) for v in value]
    return value


def without_steps(data):
    for account in (data.get("auth") or {}, *((data.get("club") or {}).get("users") or [])):
        for key in HERE:
            account.pop(key, None)
    return data


def collect(main, secrets=False):
    """A user who never logged in and a club that was never used have no settings of their own yet."""
    def data(config):
        kept = without_steps({k: copy.deepcopy(v) for k, v in config.data.items() if k not in NEVER})
        return kept if secrets else without_secrets(kept)

    names = [u["name"] for u in main["club"]["users"] if (folder(main, u["name"]) / "config.json").exists()]
    return {"file": "EasyRIG settings", "format": 1, "version": __version__, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "passwords": secrets,
            "station": data(main), "club": data(UserConfig(main, None)) if (main.dir / "club" / "config.json").exists() else None,
            "users": {name: data(UserConfig(main, name)) for name in names}}
