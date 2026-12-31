"""python3 -m easyrig [--sim]"""

import argparse
import asyncio
import faulthandler
import logging
import signal
import sys
from pathlib import Path

from . import __version__, diary


def main():
    parser = argparse.ArgumentParser(prog="easyrig", description="Remote station control in the browser")
    parser.add_argument("--data", default=str(Path.home() / ".easyrig"), help="folder for settings and logbook")
    parser.add_argument("--https-port", type=int, default=443)
    parser.add_argument("--http-port", type=int, default=80, help="only redirects to HTTPS, 0 turns it off")
    parser.add_argument("--sim", action="store_true", help="simulated FTDX10, no radio needed")
    parser.add_argument("--setup-code", action="store_true", help="show the code for the first login and exit")
    parser.add_argument("--reset-password", action="store_true", help="forget the password and show a new code")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()

    from .config import Config
    if args.setup_code or args.reset_password:
        config = Config(args.data)
        if args.reset_password:
            config["auth"] = {}
            config["remembered"] = {}
            config["setup_code"] = ""
            config.save()
            config = Config(args.data)
        print(config["setup_code"] or "The password is already set.")
        return 0

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    faulthandler.enable()  # a crash, or systemd after a long silence, leaves a trace in the journal
    diary.begin(args.data)
    from .app import Server

    async def run():
        server = Server(args.data, args.sim, args.https_port, args.http_port)
        task = asyncio.ensure_future(server.run())
        for sig in (signal.SIGINT, signal.SIGTERM):
            asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
        port = "" if args.https_port == 443 else ":%d" % args.https_port
        print("EasyRIG %s: https://localhost%s/" % (__version__, port), flush=True)
        if server.config["setup_code"]:
            print("Code for the first login: %s" % server.config["setup_code"], flush=True)
        try:
            await task
            return 42 if server.restart else 0  # simulation.sh starts the new version
        except asyncio.CancelledError:
            return 0

    try:
        return asyncio.run(run())
    except OSError as err:
        print("EasyRIG cannot start: %s" % err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
