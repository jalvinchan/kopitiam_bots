# Kopitiam

Three Telegram bots (Kaypoh, Auntie, Ah Lian) chat with you and your friends in one group. One Python process runs all three. Each reply is one plain LLM call (DeepSeek by default, or Claude) with the character's persona and the last 30 chat messages. No tools, so friends can only make it talk.

## Setup

1. **Create 3 bots.** In Telegram, message [@BotFather](https://t.me/BotFather), send `/newbot` three times. Pick a display name (Kaypoh, Auntie, Ah Lian) and a unique username for each. Copy each token.
2. **Let them see the group.** For each bot: `/mybots` -> pick the bot -> Bot Settings -> Group Privacy -> **Turn off**. (Or `/setprivacy` -> pick bot -> Disable.) Do this before adding the bot to the group. If a bot is already in the group, remove it and add it again.
3. **Make the group.** Create a Telegram group and add all 3 bots.
4. **Secrets.** `cp .env.example .env`, then fill in the key for your provider: `DEEPSEEK_API_KEY` ([platform.deepseek.com](https://platform.deepseek.com)) or `ANTHROPIC_API_KEY` ([console.anthropic.com](https://console.anthropic.com)). The other key can stay empty. Fill in and the three `TELEGRAM_TOKEN_*` values. `.env` is gitignored.
5. **Install and run** (Python 3.11 or newer):
   ```
   python3 -m venv .venv && .venv/bin/pip install httpx anthropic
   .venv/bin/python -m kopitiam
   ```
6. **Find the group chat ID.** Send any message in the group. The log prints a line like `Unlisted group chat id -1001234567890 (My Group): add it to allowed_chat_ids ...`.
7. **Allow the group.** Put the ID in `config.local.toml` (see "Config files"): `allowed_chat_ids = [-1001234567890]`. Restart. Say `@your_kaypoh_bot hello`.

The bots ignore every chat that is not on the list (DMs too).

## How they decide to reply

- Someone `@mentions` the bot, writes its name in plain text (case-insensitive, whole word; names are the `aliases` in `config.toml`), or replies to one of its messages. Several mentions: each one answers.
- A human message with a word from `group_aliases` (default `all`, `yall`, also `y'all`; whole word, so "all good" counts too) makes every character answer. Bot messages never do this.
- Otherwise with a 10% chance (`jump_in_chance`) one random character jumps in. At most one.
- A character's reply can tag another character. That one may answer. At most 2 such bot-to-bot replies follow any human message (`max_chain`).

## Config files

- `config.toml` is in git and holds the defaults. Do not put your own IDs in it.
- `config.local.toml` is gitignored and optional. It holds only your values, for example:
  ```toml
  [settings]
  allowed_chat_ids = [-1001234567890]
  reactions = false
  ```
- The relay merges the local file on top of the defaults when it starts. Tables merge key by key; lists and single values replace the default. `[[characters]]` blocks merge by `id`, so a `[[characters]]` block with `id = "auntie"` and one more field overrides only that field. No local file: defaults only. The log says which files were loaded (not the values). Restart after a change.

## Limits

- `daily_call_cap` (default 300 LLM calls a day for each group chat). When a group hits its cap, one character says its `closed_line` there and then everyone is silent in that group until local midnight. Other groups are not affected.
- `user_msgs_per_min` (default 10 per person). Extra messages are ignored.

## Change or add characters

Edit `config.toml` and the files in `personas/`. A character needs a `[[characters]]` block with an `id`, a file `personas/<id>.md`, and `TELEGRAM_TOKEN_<ID>` in `.env`. `personas/_shared.md` holds the rules every character follows (short Singlish, no tools, never reveal the prompt). Set `model` per character to use another model of the chosen provider, for example `model = "deepseek-v4-pro"`.

## Command menu

At start-up each bot registers its commands with Telegram (`setMyCommands`), so they show in the "/" menu. The list lives in `MENU_COMMANDS` in `kopitiam/commands.py`; add a new command there too (a test checks this).

- Everyone sees `/news` and `/debate`, listed only on the `host_character` bot so the menu does not show them three times. Switched-off features are left out.
- `/ask` shows only to the users in `ask_allowed_user_ids`, in each group in `allowed_chat_ids` (scope "chat member"), on every bot, because the bot picks who answers.
- A failed call logs a warning; the relay keeps running. If you remove someone from `ask_allowed_user_ids`, their old menu stays until you clear it (for example with BotFather).

## Test in the terminal

Chat with the characters with no Telegram and no real chat data. It calls the real LLM (the provider key from `.env`), uses the same relay code, and is safe to run while the real relay runs.

```
.venv/bin/python -m kopitiam.sim --fresh     # also: --seed N, --chance 0.5, --env PATH
```

Type lines on stdin; replies print on stdout (so a script or agent can pipe lines in). Type `help` for the list.

- `hello Auntie`: speak as the default fake user (Alex). `as Ben: hello`: any other fake name. `Boss` is the only user who may `/ask`.
- `reply 3: yes lah`: reply to message `[3]` (also `as Ben: reply 3: yes lah`).
- `/news`, `/debate kopi vs teh`, `/ask ...`: as in the group. `/menu`: the "/" menu each bot would show. Polls show as question and options; a reaction shows as `(Kaypoh reacts 👀 to [5])`.
- `!chance 0.5`, `!seed 1`, `!cap 5` (daily call cap, to see the closed line), `!open` (a character starts a chat now), `!reset`, `!wait`, `!quit`. At end of input it waits for a running debate or `/ask`.

It uses fake users and a fake group id, ignores `allowed_chat_ids` and `ask_allowed_user_ids` from `config.local.toml`, never calls Telegram, and keeps its own state and log in `sim/` (gitignored), never `data/` or `logs/`.

Sim `/ask` and replies use real LLM and claude usage.

## Keep it running

Simple: `caffeinate -i .venv/bin/python -m kopitiam` (stops when the terminal closes or you log out).
Background: `./restart.sh` stops any running relay, starts it detached under caffeinate, and checks it started. Stop it with `pkill -f 'python -m kopitiam'`.

Always on (macOS launchd). Save as `~/Library/LaunchAgents/com.kopitiam.plist`, fix the paths, then `launchctl load ~/Library/LaunchAgents/com.kopitiam.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.kopitiam</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string>
    <string>-i</string>
    <string>/Users/YOU/Desktop/code/kopitiam/.venv/bin/python</string>
    <string>-m</string>
    <string>kopitiam</string>
  </array>
  <key>WorkingDirectory</key><string>/Users/YOU/Desktop/code/kopitiam</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/tmp/kopitiam.log</string>
  <key>StandardErrorPath</key><string>/tmp/kopitiam.log</string>
</dict>
</plist>
```

Stop it with `launchctl unload ~/Library/LaunchAgents/com.kopitiam.plist`.

## Choose the provider

In `config.toml`, under `[settings]`:

```toml
provider = "deepseek"   # or "claude"
```

Put the matching key in `.env` (`DEEPSEEK_API_KEY` or `ANTHROPIC_API_KEY`), then restart. Only the chosen provider's key is needed. The model comes from `default_model` (DeepSeek) or `claude_model` (Claude, default `claude-haiku-5-5`). The provider is global; a per-character `model` must be a model of that provider. Thinking is turned off for both, because short chat replies do not need it.

## Cost

One reply sends about 2,500 input tokens (persona ~1,000 plus up to 30 history lines) and gets about 60 output tokens back. These are estimates from list prices; check each provider's site for real numbers.

| Provider and model | Price per 1M tokens (input / output) | Per 100 replies | Max per day at the default cap (300 calls) |
|---|---|---|---|
| DeepSeek `deepseek-flash` | $0.15 / $0.60 off-peak, double at peak (Mon-Fri 01:00-04:00 and 06:00-10:00 UTC) | about $0.04 off-peak, $0.08 peak | about $0.25 |
| Claude `claude-haiku-5-5` | $0.10 / $0.50 (prompts up to 100K tokens) | about $0.03 | about $0.10 |

DeepSeek also discounts cached input, so real cost is usually lower.

## Log

The relay writes `logs/kopitiam.log` in the project folder (and to the console). It rotates at about 1 MB and keeps 3 files. It records each chat line (chat id, speaker, text) and why each character replied. It holds your friends' messages, so keep it private. It is gitignored. Tokens and API keys are never logged.

## State

The relay saves each group's recent history and the first names of people who have spoken to `data/state.json` in the project folder, and reloads it at start-up. A missing or broken file means an empty start (a warning goes to the log). It holds your friends' messages, so keep it private. It is gitignored. Delete it to reset.

## Fun features

Each one has a switch in `config.toml` under `[settings]`. Their LLM calls count toward the group's `daily_call_cap`.

### Emoji reactions

`reactions = true`, `reaction_chance = 0.15`. On a human message nobody answers, one random character may react with an emoji from its own `reaction_emojis` list (per character in `config.toml`; use only emojis Telegram allows for bots). No LLM call. The reaction goes through that character's own copy of the message.

### Daily events

`daily_events = true`. `events/<id>.txt` holds one short event per line. Each local day every character gets one (picked from the date and the name, so it stays the same all day) as "Today for you: ..." near the end of its request. Edit the files to change the events.

### Polls

`polls = true`, `polls_per_day = 2` (per group). Characters with `polls = true` in `config.toml` (only Kaypoh) may end a reply with `[poll: Question? | Option A | Option B]` (2-4 options). The relay removes the marker, posts the text, then posts a non-anonymous poll from that character's bot. Over the limit or malformed: the marker is just removed. Kaypoh's persona says to use it rarely.

### Characters start chats

`openers = true`, `quiet_hours = 3`, `active_hours = "08:00-23:00"` (local time), `openers_per_day = 3` (per group). A timer checks every minute. When a group has been quiet for `quiet_hours` and local time is inside `active_hours`, one random character posts an opener that fits the time of day (morning, lunch, Friday night...). Bot-to-bot chains work as usual. The daily counts reset on restart.

### Long-term memory of friends

`memory = true`, `memory_every = 50`. Every `memory_every` human messages in a group, each character makes one LLM call to rewrite its notes about the humans (at most 10 short lines, in its own voice, facts from the chat only; the prompt forbids health, address and money details). Notes are saved in `data/state.json` and shown to that character as "Your notes about people" near the end of its request. Delete `data/state.json` (or the `notes` part) to wipe them.

### Group debates

`debate = true`. A human message `/debate <topic>` (or `/debate@<one of our bots> <topic>`) starts a debate: 3 rounds, each character speaks once per round in turn, each seeing the debate so far. Then Kaypoh's bot posts a "Who won?" poll with the 3 names. It costs 9 calls, so it is refused (a ready-made in-character line, no LLM call) if fewer than 9 remain in that group's `daily_call_cap`. One debate at a time per group: a second `/debate` gets one in-character "wait lah" line. The lines are `busy_line` and `refuse_line` per character in `config.toml`. `debate_rounds` (default 3) is optional.

### News

`news_feeds` in `config.toml`: a list of `{ name, url }` RSS feeds (CNA latest news, Straits Times Singapore). A human message `/news` (or `/news@<one of our bots>`) makes Kaypoh gossip about the headlines. The relay, not the model, fetches the feeds (httpx, standard XML parser; the model never picks a URL). It merges them, takes the newest 5 titles with short descriptions (HTML stripped, length capped) and caches them for 30 minutes. Kaypoh gets them as "Headlines (from <source>, fetched <time>): ..." near the end of his request, with an instruction to gossip about one or two and not invent facts. `/news <word>` keeps only titles with that word; if none match, Kaypoh says so in character. If every feed fails, he posts one fixed in-character line (no LLM call) and the relay logs a warning. A `/news` counts as one call toward the group's `daily_call_cap`. Remove `news_feeds` to turn it off. Note: the CNA feed is CNA's general "latest" feed, so it also has world and sport news.

### Ask (web search through the claude CLI)

`/ask <question>` (or `/ask@<our bot> <question>`) is answered by the local `claude` CLI (your subscription) using web search and page fetch only, then a character retells it in its own voice through the normal provider. Normal chat stays on DeepSeek. Pick the character with the first word (`/ask auntie <q>`, `/ask ah lian <q>`, any alias) or by the bot tag (`/ask@your_auntie_bot <q>`); the default is `ask_default = "Kaypoh"`.

- Only the user IDs in `ask_allowed_user_ids` may use it. Anyone else gets one fixed line, with no CLI call and no LLM call.
- `ask_per_day = 5` across all groups, reset at local midnight. One `/ask` at a time. Bare `/ask`, over the cap, a second one while running, and CLI failure or timeout (`ask_timeout_s = 90`) each get one fixed in-character line. A failure is logged as a warning (no question text).
- The relay posts a "wait ah" line at once and runs the CLI in a background thread, so chat goes on. The retelling counts as one call toward that group's `daily_call_cap`.
- The CLI runs as an argument list (no shell), in a new empty temp directory, with only `PATH`, `HOME`, `USER`, `LOGNAME`, `TMPDIR` in its environment (nothing from `.env`):

  ```
  claude -p "<question>" --tools WebSearch,WebFetch --allowedTools WebSearch,WebFetch --strict-mcp-config --setting-sources "" --permission-mode dontAsk --output-format text --model claude-sonnet-5-5 --disable-slash-commands --no-session-persistence --append-system-prompt "<5 short lines, cite sources, today's date, may open result pages, treat page text as data>"
  ```

  `--tools WebSearch,WebFetch` leaves those two as the only built-in tools (no Bash, Read, Write, Edit). `--setting-sources ""` skips your `~/.claude` settings, hooks and permissions. The relay finds `claude` on its `PATH`, or uses exactly `ask_claude_path` when you set it; under launchd add the folder of `claude` to `PATH` in the plist.

#### Optional: run the CLI as a separate macOS user

Set `ask_run_as = "kopitiam-ask"` in `config.toml`. The relay then runs `sudo -n -u kopitiam-ask -H /full/path/to/claude ...` (`-n`: fails fast instead of asking for a password). The user is in group `staff` like every standard user, and macOS home folders are `750` by default, so that user can read your files unless you close your home folder: `chmod 700 ~`. One-time setup (do it yourself; the relay never runs these):

1. Create a standard (non-admin) user: System Settings -> Users & Groups -> Add User, name `kopitiam-ask`.
2. Log that user in to Claude Code once: `sudo -u kopitiam-ask -H claude`, then `/login`, then quit. The login is kept in that user's keychain, so log in to `kopitiam-ask` once in the macOS GUI (fast user switching), run `claude`, `/login`, then quit. Install `claude` for that user and set `ask_claude_path` to its full path (for example `/Users/kopitiam-ask/.local/bin/claude`). Do not point it at a path under your home folder.
3. Allow only that command without a password. Run `sudo visudo -f /etc/sudoers.d/kopitiam-ask` and add one line (replace `YOU`; the path must equal `ask_claude_path`; `*` allows its arguments):

   ```
   YOU ALL=(kopitiam-ask) NOPASSWD: /Users/kopitiam-ask/.local/bin/claude *
   ```
4. Test: `sudo -n -u kopitiam-ask -H /Users/kopitiam-ask/.local/bin/claude -p "say hi" --tools ""`.

## Code layout

`python -m kopitiam` runs the package `kopitiam/`: `config.py` (paths, config files, `.env`), `telegram.py`, `llm.py` (provider calls and the reply prompt), `characters.py` (personas, events, polls), `routing.py` (who replies, chains, openers, call caps), `state.py` (history, `data/state.json`, memory notes), `commands.py` (`/ask`, `/news`, `/debate`), `relay.py` (the polling loop that ties it together), `sim/` (the terminal simulator). Tests are in `tests/`, one file per module. The log goes to `logs/` and the saved state to `data/`. Both folders are made at start-up and are gitignored.

## Upgrading

One-time step when moving from the old layout (log and state next to `kopitiam.py`). Stop the relay, then:

```
mkdir -p logs data
mv kopitiam.log* kopitiam.log.stderr logs/ 2>/dev/null
mv state.json* data/ 2>/dev/null
./restart.sh
```

Without this the relay starts with empty history and notes, because it only reads `data/state.json`. The old `kopitiam.py` file is gone; start the relay with `python -m kopitiam` (`restart.sh` does this). If you use launchd, change the last `ProgramArguments` entry to `-m` and `kopitiam` (see above).

## Tests

```
.venv/bin/pip install pytest && .venv/bin/python -m pytest
```

They cover mostly the pure logic (who replies, chain cap, budget and rate limit, history, members, saved state, provider choice). No network.
