"""`python -m kopitiam.sim`: chat with the characters in a terminal. Line in on stdin, text out on stdout."""

import argparse
import logging
import logging.handlers
import random
import sys
import time
from datetime import time as dtime, timedelta

from pathlib import Path

from ..config import HERE
from .parse import (
    ASK_USER, DEFAULT_USER, FAKE_USERS, SIM_CHAT_ID, Roster, build_tap, build_update, format_menu, parse_line,
    sim_paths,
)
from .world import Board, build_relay

HELP = f"""Type a line to speak as {DEFAULT_USER}. More:
  as Ben: hello          speak as another fake user (any name; {', '.join(FAKE_USERS)} are preset)
  reply 3: yes lah       reply to message [3] (combine: as Ben: reply 3: yes lah)
  /news  /debate <topic>  /ask <question> (only {ASK_USER} may /ask: as {ASK_USER}: /ask ...)
  tap 2                  tap button 2 of the last topic picker (also as Ben: tap 2)
  /menu                  the "/" command menu each bot shows
  !chance 0.5            jump-in chance now     !seed 1   repeatable random choices
  !cap 5                 daily call cap (try the closed line)
  !open                  a character opens a chat now (ignores quiet hours and unanswered openers)
  !wait                  wait for a running debate or /ask    !reset  clear state    !quit"""


def setup_logging(paths):
    paths.folder.mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(paths.log, maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log = logging.getLogger("kopitiam")
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    log.propagate = False
    logging.getLogger("httpx").setLevel(logging.WARNING)


class Sim:
    def __init__(self, paths, board, env_path, fresh):
        self.paths, self.board, self.env_path = paths, board, env_path
        self.roster = Roster()
        if fresh:
            self.paths.state.unlink(missing_ok=True)
        self.relay = build_relay(HERE, paths, board, env_path)
        self.board.last = 0

    def say(self, line):
        self.board.show(line)

    def reset(self):
        self.wait()
        self.paths.state.unlink(missing_ok=True)
        old = self.relay
        self.relay = build_relay(HERE, self.paths, self.board, self.env_path)
        self.relay.chance = old.chance
        self.relay.rng = old.rng
        self.relay.budget.daily_cap = old.budget.daily_cap
        self.board.messages.clear()
        self.board.picker = None
        self.board.last = 0
        self.say("(state cleared)")

    def wait(self):
        while self.relay.debating or self.relay.asking:
            time.sleep(0.5)

    def chat(self, cmd):
        name, user_id = self.roster.get(cmd.user)
        quoted = None
        if cmd.reply_to:
            quoted = self.board.quoted(cmd.reply_to)
            if quoted is None:
                self.say(f"(no message [{cmd.reply_to}] yet)")
                return
        n = self.board.add(user_id, name, cmd.text)
        reply = f" (replying to [{cmd.reply_to}])" if cmd.reply_to else ""
        self.say(f"[{n}] {name}{reply}: {cmd.text}")
        update = build_update(n, user_id, name, cmd.text, quoted)
        for bot in self.relay.bots:  # the real relay gets one copy per bot; it must handle the message once
            self.relay.handle_update(update, bot)

    def tap(self, cmd):
        name, user_id = self.roster.get(cmd.user)
        if self.board.picker is None or not 1 <= cmd.button <= len(self.board.picker[2]):
            self.say(f"(no button {cmd.button} to tap)")
            return
        message_id, bot_id, data = self.board.picker
        self.board.taps += 1
        self.say(f"({name} taps {cmd.button} on [{message_id}])")
        bot = next(b for b in self.relay.bots if b.id == bot_id)  # only the sender gets the tap
        self.relay.handle_update(build_tap(self.board.taps, user_id, name, message_id, data[cmd.button - 1]), bot)

    def menu(self):
        scopes = []
        for api in self.relay.api.values():
            api.menus.clear()
        self.relay.register_commands()
        for bot in self.relay.bots:
            for scope, commands in self.relay.api[bot.id].menus:
                scopes.append((bot.name, scope, commands))
        for line in format_menu(scopes):
            self.say(line)

    def open_now(self):
        r = self.relay
        r.last_activity[SIM_CHAT_ID] = r.now() - timedelta(hours=r.quiet_hours + 1)
        r.active_hours = (dtime.min, dtime.max)
        r.openers_per_day = 10**6
        r.waiting_openers.pop(SIM_CHAT_ID, None)
        r.maybe_open(SIM_CHAT_ID)

    def control(self, cmd):
        r = self.relay
        try:
            if cmd.control == "help":
                self.say(HELP)
            elif cmd.control == "menu":
                self.menu()
            elif cmd.control == "chance":
                r.chance = float(cmd.arg)
                self.say(f"(jump-in chance = {r.chance})")
            elif cmd.control == "seed":
                r.rng = random.Random(int(cmd.arg))
                self.say(f"(seed = {cmd.arg})")
            elif cmd.control == "cap":
                r.budget.daily_cap = int(cmd.arg)
                self.say(f"(daily call cap = {cmd.arg}; used today: {r.budget.calls.get(SIM_CHAT_ID, 0)})")
            elif cmd.control == "open":
                self.open_now()
            elif cmd.control == "reset":
                self.reset()
            elif cmd.control == "wait":
                self.wait()
        except ValueError:
            self.say(f"(bad value for !{cmd.control}: {cmd.arg!r})")

    def run(self, lines):
        self.say(f"Kopitiam sim: group 'Sim', characters {', '.join(b.name for b in self.relay.bots)}. Type help.")
        for line in lines:
            cmd = parse_line(line)
            if cmd.kind == "control" and cmd.control == "quit":
                break
            if cmd.kind == "chat":
                self.chat(cmd)
            elif cmd.kind == "tap":
                self.tap(cmd)
            elif cmd.kind == "control":
                self.control(cmd)
            elif cmd.kind == "error":
                self.say(f"(? {cmd.text})")
        self.wait()


def main():
    ap = argparse.ArgumentParser(description="Chat with the Kopitiam characters in the terminal (no Telegram).")
    ap.add_argument("--fresh", action="store_true", help="start with empty history and notes")
    ap.add_argument("--env", help="path of the .env with the provider key (default: .env in the project)")
    ap.add_argument("--seed", type=int, help="seed for repeatable random choices")
    ap.add_argument("--chance", type=float, help="jump-in chance, 0 to 1")
    args = ap.parse_args()
    paths = sim_paths(HERE)
    setup_logging(paths)
    sim = Sim(paths, Board(sys.stdout), Path(args.env) if args.env else None, args.fresh)
    if args.seed is not None:
        sim.relay.rng = random.Random(args.seed)
    if args.chance is not None:
        sim.relay.chance = args.chance
    try:
        sim.run(sys.stdin)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
