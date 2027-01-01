"""Club station: several users, one of them at the station at a time, for a limited time."""

import asyncio
import hashlib
import re
import time
from pathlib import Path

from .auth import ADMIN
from .bands import BY_NAME
from .config import Config
from .logbook import Logbook
from .lookup import Lookup
from .tasks import end
from .upload import Uploader
from .winlink import Winlink

AWAY = 120  # seconds without an open page until the station is free again


def find_user(config, name):
    """The stored user, upper and lower case do not matter."""
    name = str(name).strip().casefold()
    return next((u for u in config["club"]["users"] if u["name"].casefold() == name), None)


def user_name(raw):
    name = str(raw or "").strip()
    if not re.fullmatch(r"\w[\w./-]{1,19}", name) or name.casefold() == ADMIN:
        raise ValueError("name")
    return name.upper() if is_call(name) else name


def is_call(name):
    return bool(re.fullmatch(r"[A-Za-z0-9/]{3,20}", name) and re.search(r"\d", name) and re.search(r"[A-Za-z]", name))


def folder(config, name):
    """Names may contain characters that a file name must not."""
    return Path(config.dir) / "users" / hashlib.sha256(name.casefold().encode()).hexdigest()[:16]


class UserConfig(Config):
    """A user's own settings. The station itself is the same for all, only call and name are his own."""

    def __init__(self, main, name):
        self.main, self.club = main, name is None  # None: the common logbook of the club station
        path = Path(main.dir) / "club" if self.club else folder(main, name)
        fresh = not (path / "config.json").exists()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        super().__init__(path, setup=False)
        if fresh:
            self.data["station"]["call"] = name if not self.club and is_call(name) else ""
            self.save()

    def __getitem__(self, key):
        own = self.data[key]
        if key != "station":
            return own
        return {**self.main["station"], "units": own.get("own_units") or self.main["station"]["units"], "call": self.main["club"]["call"] if self.club else own["call"], "name": own["name"]}


class Member:
    """Everything that belongs to one user or, without a name, to the club: settings, logbook, callbook access and uploads."""

    def __init__(self, main, name, sim, desk):
        self.config = UserConfig(main, name)
        self.log, self.lookup = Logbook(self.config.dir), Lookup(self.config)
        self.uploader = Uploader(self.config, self.log, sim, lambda: main["services"]["clublog"]["key"])
        self._task = asyncio.ensure_future(self.uploader.run())
        self.winlink = Winlink(self.config, main, sim, desk, name)

    async def close(self):
        await self.winlink.close()
        await end(self._task)
        self.log.close()


def forget_accounts(main, name):
    """A deleted user: his passwords go, his logbook stays on the computer."""
    path = folder(main, name) / "config.json"
    if path.exists():
        path.unlink()


def station(config):
    """The user that stands for the club station, if it has been entered as one."""
    return next((u for u in config["club"]["users"] if u.get("club")), None)


def check_settings(raw):
    def whole(key):
        value = int(raw.get(key) or 0)
        if not 0 <= value <= 1440:
            raise ValueError("invalid")
        return value

    idle = int(raw.get("idle_minutes") or 30)
    if not 1 <= idle <= 1440:
        raise ValueError("invalid")
    call = str(raw.get("call") or "").strip().upper()
    if call and not (re.fullmatch(r"[A-Z0-9/]{3,20}", call) and is_call(call)):
        raise ValueError("call")
    return {"on": bool(raw.get("on")), "minutes": whole("minutes"), "pause": whole("pause"), "call": call, "two": raw.get("two") is not False, "idle": raw.get("idle") is True, "idle_minutes": idle}


def is_admin(config, name):
    """The built-in account, or a user with that right."""
    return name == ADMIN or bool(name and (find_user(config, name) or {}).get("admin"))


def is_keeper(config, name):
    """A QSL manager looks after all logbooks. The built-in account has every right, always."""
    return name == ADMIN or bool(name and (find_user(config, name) or {}).get("qsl"))


def may_send(config, name, band):
    """Each user can be limited to some bands; administrators are not, they could change it anyway."""
    bands = None if is_admin(config, name) else (find_user(config, name) or {}).get("bands")
    return bands is None or band in bands


def at_desk(config, name):
    """A QSL manager who may not transmit anywhere: he only needs the logbooks, never the station, and so he keeps nobody from it."""
    return is_keeper(config, name) and not is_admin(config, name) and (find_user(config, name) or {}).get("bands") == []


def check_bands(raw):
    """None: all. Otherwise a list in the usual order."""
    if raw is None:
        return None
    if not isinstance(raw, list) or any(b not in BY_NAME for b in raw):
        raise ValueError("invalid")
    return None if len(set(raw)) == len(BY_NAME) else [b for b in BY_NAME if b in raw]


def owner(config):
    """The name of the built-in account at the login."""
    return config["owner"] or ADMIN


ACCESS = ("both", "local", "remote")  # from where a user may come
LOGS = {"own": ["own"], "both": ["own", "club"], "club": ["club"]}  # which logbooks a user may use


def logs_of(user):
    return LOGS[user.get("log", "own")]


class Seat:
    """One browser at a time, with as many windows as it likes. There is one seat for administrators and one for users.

    It stays taken while a page is open, and for a short time after that.
    """

    def __init__(self, clock=time.monotonic):
        self.clock, self.token, self.user, self._seen = clock, None, None, 0

    def free(self):
        return self.token is None or self.clock() - self._seen > AWAY

    def take(self, token, user):
        """True if this browser has the seat now."""
        if token != self.token and not self.free():
            return False
        self.token, self.user, self._seen = token, user, self.clock()
        return True

    def leave(self, token):
        if token == self.token:
            self.token = self.user = None


class Turns:
    """Who is at the station and for how long. The administrator is not counted here.

    The time runs while a page is open. Whoever leaves early keeps the rest; the full time is
    there again after the break. So logging out and in again does not extend it.
    Time and break are only for those who come from outside: in the network of the station nobody has a limit.
    """

    def __init__(self, config, clock=time.monotonic):
        self.config, self.clock = config, clock
        self.holder, self._left, self._gone, self.local = None, {}, {}, False  # local: the one at the station is in its network
        self._ticked = self._seen = clock()

    def left(self):
        """Seconds of the one at the station, None without a limit."""
        value = None if self.local else self._left.get(self.holder)
        return None if value is None else max(0, int(value + 0.999))

    def _fill(self, user):
        """The full time after the break, or what is left. Returns the seconds until the break is over."""
        club = self.config["club"]
        rest = self._gone[user] + club["pause"] * 60 - self.clock() if user in self._gone else 0
        if not club["minutes"]:
            self._left[user] = None
        elif rest <= 0 or self._left.get(user) is None:
            self._left[user] = club["minutes"] * 60
        return rest

    def take(self, user, local=False):
        """Go to the station. Returns {} or the reason why not."""
        if self.holder == user:
            return {}
        if self.holder:
            return {"error": "occupied", "user": self.holder, "seconds": self.left()}
        now, rest = self.clock(), self._fill(user)
        if not local and self._left[user] is not None and self._left[user] <= 0:
            return {"error": "pause", "seconds": int(rest + 0.999)}
        self.holder, self._ticked, self._seen, self.local = user, now, now, local
        return {}

    def leave(self, used_up=False):
        if self.holder:
            if used_up:
                self._left[self.holder] = 0
            if used_up or not self.local:
                self._gone[self.holder] = self.clock()
            self.holder, self.local = None, False

    def forget(self, user):
        if self.holder == user:
            self.holder, self.local = None, False
        self._left.pop(user, None)
        self._gone.pop(user, None)

    def tick(self, present, local=()):
        """Call this every second. local: those present who are in the network of the station. Returns the user whose time has just run out."""
        now = self.clock()
        passed, self._ticked = now - self._ticked, now
        if not self.holder:
            return None
        if self.holder in present and self.local != (self.holder in local):
            self.local = not self.local
            if self.local:
                self._gone[self.holder] = now
            else:
                self._fill(self.holder)
        if self._left[self.holder] is not None and not self.local:
            self._left[self.holder] -= passed
            if self._left[self.holder] <= 0:
                user = self.holder
                self.leave(used_up=True)
                return user
        if self.holder in present:
            self._seen = now
        elif now - self._seen > AWAY:
            self.leave()
        return None

    def changed(self, old_minutes):
        """New limit: it also counts for the one at the station."""
        new = self.config["club"]["minutes"]
        for user, left in list(self._left.items()):
            if not new:
                self._left[user] = None
            elif left is None:
                self._left[user] = new * 60
            elif left > 0:
                self._left[user] = max(1, left + (new - old_minutes) * 60)
