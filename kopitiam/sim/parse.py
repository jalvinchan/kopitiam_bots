"""Pure logic of the simulator: paths, fake users, input lines, and the fake Telegram update. No I/O."""

import re
from dataclasses import dataclass
from pathlib import Path

SIM_CHAT_ID = -100999  # fake group id; never a real one
FIRST_EXTRA_USER_ID = 9100
FAKE_USERS = {"Alex": 9001, "Ben": 9002, "Cher": 9003, "Boss": 9000}  # fake names and ids only
DEFAULT_USER = "Alex"
ASK_USER = "Boss"  # the only fake user on the /ask allow list

CONTROLS = {"menu", "help", "chance", "seed", "cap", "open", "reset", "wait", "quit"}


@dataclass
class SimPaths:
    folder: Path
    state: Path
    log: Path


def sim_paths(root):
    """Where the simulator keeps its own state and log: <root>/sim/. Never data/ or logs/."""
    folder = Path(root) / "sim"
    return SimPaths(folder, folder / "state.json", folder / "sim.log")


class Roster:
    """Fake users by name (case-insensitive). A new name gets the next fake id."""

    def __init__(self):
        self.ids = dict(FAKE_USERS)
        self.next_id = FIRST_EXTRA_USER_ID

    def get(self, name):
        """(canonical name, id) for this name; makes a new fake user if it is new."""
        for known, user_id in self.ids.items():
            if known.lower() == name.lower():
                return known, user_id
        self.ids[name] = self.next_id
        self.next_id += 1
        return name, self.ids[name]


@dataclass
class Command:
    kind: str  # "chat", "tap", "control", "error", "empty"
    user: str = ""  # chat, tap: speaker name as typed
    text: str = ""  # chat: message text; error: reason
    reply_to: int = 0  # chat: message number replied to, 0 = none
    control: str = ""  # control: name
    arg: str = ""  # control: rest of the line
    button: int = 0  # tap: button number on the last picker


_AS = re.compile(r"as\s+([^\s:][^:]{0,29}?)\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)
_TAP = re.compile(r"tap\s+(\d+)$", re.IGNORECASE)
_REPLY = re.compile(r"reply\s+(\d+)\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)


def parse_line(line):
    """One input line -> Command.

    `!name [arg]` is a sim control; `help` and `/menu` show the menu. Otherwise a chat line:
    [as NAME:] [reply N:] text, or [as NAME:] tap N. A plain line is the default fake user."""
    line = line.strip()
    if not line:
        return Command("empty")
    if line.lower() in ("help", "/menu"):
        return Command("control", control="help" if line.lower() == "help" else "menu")
    if line.startswith("!"):
        name, _, arg = line[1:].partition(" ")
        name = name.lower()
        if name not in CONTROLS:
            return Command("error", text=f"unknown control !{name}; try help")
        return Command("control", control=name, arg=arg.strip())
    user, text = DEFAULT_USER, line
    m = _AS.match(text)
    if m:
        user, text = m.group(1).strip(), m.group(2)
    m = _TAP.match(text.strip())
    if m:
        return Command("tap", user=user, button=int(m.group(1)))
    reply_to = 0
    m = _REPLY.match(text.strip())
    if m:
        reply_to, text = int(m.group(1)), m.group(2)
    text = text.strip()
    if not text:
        return Command("error", text="empty message")
    return Command("chat", user=user, text=text, reply_to=reply_to)


def build_update(number, user_id, user_name, text, quoted=None, chat_id=SIM_CHAT_ID):
    """The Telegram update dict the relay expects. `number` is the message id and, as `date`, keeps
    two identical lines apart (the relay treats same chat, user, date and text as one message)."""
    msg = {
        "message_id": number, "date": number, "text": text,
        "chat": {"id": chat_id, "type": "group", "title": "Sim"},
        "from": {"id": user_id, "is_bot": False, "first_name": user_name},
    }
    if quoted:
        msg["reply_to_message"] = quoted
    return {"update_id": number, "message": msg}


def build_tap(number, user_id, user_name, message_id, data, chat_id=SIM_CHAT_ID):
    """The callback_query update for a tap on a button of message `message_id`."""
    return {"update_id": number, "callback_query": {
        "id": str(number), "data": data,
        "from": {"id": user_id, "is_bot": False, "first_name": user_name},
        "message": {"message_id": message_id, "chat": {"id": chat_id, "type": "group", "title": "Sim"}},
    }}


def format_menu(scopes):
    """Text lines for the "/" menu. `scopes` is [(bot name, scope type, [{command, description}])]."""
    lines = []
    for bot_name, scope, commands in scopes:
        if not commands:
            continue  # a bot with no menu adds nothing
        who = "everyone" if scope == "default" else "owner only"
        shown = ", ".join(f"/{c['command']}" for c in commands) or "(none)"
        lines.append(f"  {bot_name} menu for {who}: {shown}")
        lines += [f"      /{c['command']} - {c['description']}" for c in commands]
    return lines
