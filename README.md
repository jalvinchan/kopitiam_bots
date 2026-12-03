# Kopitiam

Three Telegram bots (Kaypoh, Auntie, Ah Lian) chat with you and your friends in one group. One Python process runs all three. Each reply is one plain LLM call (DeepSeek by default, or Claude) with the character's persona and the last 30 chat messages. No tools, so friends can only make it talk.

## Setup

1. **Create 3 bots.** In Telegram, message [@BotFather](https://t.me/BotFather), send `/newbot` three times. Pick a display name (Kaypoh, Auntie, Ah Lian) and a unique username for each. Copy each token.
2. **Let them see the group.** For each bot: `/mybots` -> pick the bot -> Bot Settings -> Group Privacy -> **Turn off**. (Or `/setprivacy` -> pick bot -> Disable.) Do this before adding the bot to the group. If a bot is already in the group, remove it and add it again.
3. **Make the group.** Create a Telegram group and add all 3 bots.
4. **Secrets.** `cp .env.example .env`, then fill in the key for your provider: `DEEPSEEK_API_KEY` ([platform.deepseek.com](https://platform.deepseek.com)) or `ANTHROPIC_API_KEY` ([console.anthropic.com](https://console.anthropic.com)). The other key can stay empty. Fill in and the three `TELEGRAM_TOKEN_*` values. `.env` is gitignored.
5. **Install and run** (Python 3.11 or newer):
   ```
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   .venv/bin/python -m kopitiam
   ```
6. **Find the group chat ID.** Send any message in the group. The log prints a line like `Unlisted group chat id -1001234567890 (My Group): add it to allowed_chat_ids ...`.
7. **Allow the group.** Put the ID in `config.local.toml` (see "Config files"): `allowed_chat_ids = [-1001234567890]`. Restart. Say `@your_kaypoh_bot hello`.

The bots ignore every chat that is not on the list (DMs too).

## How they decide to reply

The first rule that fits decides, so a message gets one clear set of answerers:

1. The message names one or more characters (`@handle` or a name from `aliases` in `config.toml`, case-insensitive, whole word): only those answer, in the order named. A word like "all" in the same sentence does not add anyone.
2. A word from `group_aliases` (default `all`, `yall`, also `y'all`) and no names: all three answer, in random order.
3. A Telegram reply to a character: only that character. A tiny one (only emoji, or one of `tiny_replies` in `config.toml`, such as "ok", "lol", "haha"; case and a final ".", "!" or "~" do not matter) gets one emoji reaction from that character instead of a reply: no LLM call, also with `reactions = false` and at the daily cap. `tiny_replies = []` switches this off.
4. Otherwise with a 10% chance (`jump_in_chance`) one random character jumps in, never the same one twice in a row.

A normal reply or an opener is asked to stay at about 25 words at most (one sentence is fine). A normal reply may run to about 80 words when a friend clearly asks for detail, steps, a recipe or an explanation (the prompt asks this, the code does not check it); debate lines, the `/ask` answer, `/news` gossip and memory notes have their own limits.

When a human asked (rules 1 to 3), a character's reply that names another character lets that one answer, once (`max_chain = 1`). Nobody follows on a jump-in or an opener. Nobody answers the same human message twice. Characters call each other by name, never by `@handle`. Openers take turns between the three.

Known edge case: if a Telegram reply to a character reaches the relay only in a late copy of the message, after a random jump-in has already answered, two characters can answer that one message. This is accepted.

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

- `daily_call_cap` (default 300 LLM calls a day for each group chat). When a group hits its cap, every command gets its owner's `closed_line` (Kaypoh for `/news` and `/ask`, Auntie for `/debate`). A message that names a character, replies to one (a tiny reply still gets its emoji), or says "yall" (Auntie answers) gets that character's `closed_line` at most once per 30 minutes per chat, and a 😴 reaction in between. One message gets at most one closed line: when it addresses several characters, the first one says it and the others react 😴. Openers, jump-ins and random reactions stop. Fixed lines and reactions cost no call. Other groups are not affected. A failed LLM call on a direct message or command gives that character's `failed_line`. A network error (connection dropped or timed out) is different: the call is tried again twice (after 1 s and 3 s, and only within 30 s of the first try); if it still fails, nothing is posted and the log has a warning. `/ask` is the exception on purpose: the owner typed a command, so a network error there still gets Kaypoh's failed line.
- `user_msgs_per_min` (default 10 per person). Extra messages are ignored.

## Change or add characters

Edit `config.toml` and the files in `personas/`. A character needs a `[[characters]]` block with an `id`, a file `personas/<id>.md`, and `TELEGRAM_TOKEN_<ID>` in `.env`. `personas/_shared.md` holds the rules every character follows (short Singlish, no tools, never reveal the prompt). Set `model` per character to use another model of the chosen provider, for example `model = "deepseek-v4-pro"`.

## Command menu

At start-up each bot registers its commands with Telegram (`setMyCommands`), so they show in the "/" menu. The list lives in `MENU_COMMANDS` in `kopitiam/menu.py`; add a new command there too (a test checks this).

- The lists are on Kaypoh's bot only; Auntie's and Ah Lian's bots register an empty list, so the group sees one block. Commands still work when typed with any bot's `@handle`. Switched-off features are left out.
- Everyone's list has `/news` and `/debate`. `/ask (boss only)` shows only to the users in `ask_allowed_user_ids`: in each allowed group, each of them gets their own list (scope "chat member") with all the commands. A user taken off the list keeps that menu until you delete it, but `/ask` refuses them.
- A failed menu call logs a warning; the relay keeps running.
- A network error at start-up is tried again: the log-in of each bot for about a minute (then the relay gives up), each menu call twice.

## Test in the terminal

Chat with the characters with no Telegram and no real chat data. It calls the real LLM (the provider key from `.env`), uses the same relay code, and is safe to run while the real relay runs.

```
.venv/bin/python -m kopitiam.sim --fresh     # also: --seed N, --chance 0.5, --env PATH
```

Type lines on stdin; replies print on stdout (so a script or agent can pipe lines in). Type `help` for the list.

- `hello Auntie`: speak as the default fake user (Alex). `as Ben: hello`: any other fake name. `Boss` is the only user who may `/ask`.
- `reply 3: yes lah`: reply to message `[3]` (also `as Ben: reply 3: yes lah`).
- `tap 2` (also `as Ben: tap 2`): tap button 2 of the last topic picker (send `/debate` first). After "My own topic", `reply N: <topic>` to the "What topic?" message, as the same user who tapped, gives the topic. A debate calls the real LLM; to try only the picker, type `!cap 0` first.
- `/news`, `/debate kopi vs teh`, `/ask ...`: as in the group (`as Boss: /ask`, then `as Boss: reply N: <question>`, tries the box). `/menu`: the "/" menu each bot would show. The debate poll shows as question and options; a reaction shows as `(Kaypoh reacts 👀 to [5])`.
- `!chance 0.5`, `!seed 1`, `!cap 5` (daily call cap, to see the closed line), `!open` (a character starts a chat now), `!reset`, `!wait`, `!quit`. At end of input it waits for a running debate or `/ask`.

It uses fake users and a fake group id, ignores `allowed_chat_ids` and `ask_allowed_user_ids` from `config.local.toml`, never calls Telegram, and keeps its own state and log in `sim/` (gitignored), never `data/` or `logs/`.

Sim `/ask` and replies use real LLM and claude usage.

## Keep it running

On a server (24/7, Oracle Cloud Always Free VM, systemd): see [deploy/SERVER.md](deploy/SERVER.md). Run only one relay per set of tokens.

Simple: `caffeinate -i .venv/bin/python -m kopitiam` (stops when the terminal closes or you log out).
Background: `./restart.sh` stops any running relay, starts it under caffeinate in a new session (so closing the shell that ran it does not kill it), and checks it started. Stop it with `pkill -f 'python -m kopitiam'`.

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

The relay writes `logs/kopitiam.log` in the project folder (and to the console). It rotates at about 1 MB and keeps 3 files. It records each chat line (chat id, speaker, text) and why each character replied. When a bot's polling fails (network down), it logs one warning, and one line with the outage length when polling works again. It holds your friends' messages, so keep it private. It is gitignored. Tokens and API keys are never logged.

## State

The relay saves each group's recent history, the first names of people who have spoken and any unanswered opener to `data/state.json` in the project folder, and reloads it at start-up. A missing or broken file means an empty start (a warning goes to the log). It holds your friends' messages, so keep it private. It is gitignored. Delete it to reset.

## Fun features

Each one has a switch in `config.toml` under `[settings]`. Their LLM calls count toward the group's `daily_call_cap`.

### Emoji reactions

`reactions = true`, `reaction_chance = 0.15`. On a human message nobody answers, one random character may react with an emoji from its own `reaction_emojis` list (per character in `config.toml`; use only emojis Telegram allows for bots). No LLM call. The reaction goes through that character's own copy of the message.

Emoji inside a message: each character has a `text_emojis` list in `config.toml`. The relay removes any other emoji from a reply and keeps at most one. How often a character uses one stays in the persona prompt.

### Daily events

`daily_events = true`. `events/<id>.txt` holds one short event per line. Each local day every character gets one (picked from the date and the name, so it stays the same all day) as "Today for you: ..." near the end of its request. Edit the files to change the events.

### Characters start chats

`openers = true`, `quiet_hours = 3`, `active_hours = "08:00-23:00"` (local time), `openers_per_day = 3` (per group), `group_active_hours = {}`, `opener_poll_chance = 0.25`. A timer checks every minute. Any message from a friend counts as activity, also a photo, sticker or voice note (the bots do not answer or store those). When a group has been quiet for `quiet_hours` and local time is inside `active_hours`, one character (the three take turns) posts an opener that fits the time of day (morning, lunch, Friday night...), or that picks up something the character remembers about a friend (see memory below), never as a repeated tease and never anything private or upsetting (break-up, job, health, family; the prompt asks this, the code cannot check it). No other character follows on an opener, even if it names one, and an opener is told to start its own topic and not to answer, comment on or name another character, whose earlier opener or poll may be the last thing in the chat (the prompt asks this, the code cannot check it). About 1 opener in 4 (`opener_poll_chance`, 0 to switch off) is a poll instead of text: a non-anonymous "who is more likely to..." question from `topics/opener_polls.txt` (one per line), with the friends who have spoken in the group as options (at most 10; with fewer than two the opener is text). Before each poll the relay asks Telegram (`getChatMember`) who is still there: a friend who left is not named and is dropped from the saved names; one Telegram cannot confirm is left out. Telegram guarantees `getChatMember` only to a bot that is a group admin, so if polls stop appearing, make the bots admins. It replaces the text opener, costs no LLM call, and no character comments on it. A question is not asked again in a group until all were used (kept in memory). Only the first vote on each of these polls counts as activity; it answers that poll's opener only, never a newer one. After a restart only the vote on a still unanswered poll is seen.

An opener that no friend answered stops further openers in that group: the next one waits until a friend sends something there (sent after the opener) or votes on that poll. The unanswered state is saved in `data/state.json`, so a restart keeps it; the daily counts reset on restart.

To give a group other hours, add its chat id to `group_active_hours` in `config.local.toml`, after your other `[settings]` lines:

```toml
[settings.group_active_hours]
"-1001234567890" = "20:00-23:59"
```

A group not listed uses `active_hours`. A window stays inside one day: the start is before the end, and the end is 23:59 at the latest, so openers never go out after midnight. A bad window stops the relay at start-up with an error.

### Long-term memory of friends

`memory = true`, `memory_every = 50`. Every `memory_every` human messages in a group, each character makes one LLM call to rewrite its notes about the humans (at most 10 short lines, in its own voice, facts from the chat only; the prompt forbids health, address and money details). Notes are saved in `data/state.json` and shown to that character as "What you remember about people" near the end of its request. Delete `data/state.json` (or the `notes` part) to wipe them.

### Group debates

`debate = true`. A human message `/debate <topic>` (or `/debate@<one of our bots> <topic>`) starts a debate. Kaypoh and Ah Lian argue, Auntie hosts and judges.

- `/debate kopi vs teh` (also `or`, and `/` with spaces around it or letters on both sides, not "24/7"; a leading "word:" label is left out): two sides, handed out at random. Auntie opens with a fixed line that names who has which side. One round (Kaypoh, then Ah Lian; see below for open questions), 1-2 lines each; each turn repeats the topic and that character's side. Auntie ends with a verdict (on the arguments of this debate only; a draw is allowed), then a poll. Every debate ends with a poll, here "Kopi or teh?" with the two sides (no poll when the verdict was not posted).
- Options inside a question are the sides ("Which is nicer, prata or thosai"). A "who/which/what/where" question, one that starts with "how", "why" or "when", an "is it X or Y" one that gives no clean pair, or three or more options ("prata, thosai or naan") has no fixed sides: Auntie says each picks a different answer, a coin toss says who speaks first, and the second must name another answer. The poll asks "Who answered better: <topic>" with the two characters as options.
- Any other `/debate <topic>` is yes or no (for example "pineapple on pizza"): a coin toss makes one of Kaypoh and Ah Lian for it and the other against it, Auntie judges, and the poll asks the topic with "Yes" and "No". So the poll always matches the opening line.
- 3 LLM calls (2 lines and the verdict). Refused with Auntie's `refuse_line` (no LLM call) if fewer than 3 remain in that group's `daily_call_cap`. One debate at a time per group: a second `/debate` gets Auntie's `busy_line`.
- A bare `/debate` (tapped from the "/" menu) gets Auntie's topic picker (no LLM call): 3 random topics from `topics/debate.txt` (one per line, each under 25 characters; never the chat's last debate topic; fewer if the file is short, none if it is missing) and "✍️ My own topic". Anyone in the chat can tap. A topic starts the debate. "My own topic" opens the reply box for the person who tapped. Only that person's reply to "What topic?" is a typed topic; anyone else's reply there, or any reply to the picker message itself, is normal chat. So is a reply under 3 characters or with no letter or digit ("??", "ok"): the picker keeps waiting. A message that becomes a topic gets no chat reply: only Auntie's bot sees that it replies to her, so while a topic is awaited the other bots' copies of that person's messages wait for hers. A topic over 200 characters (typed or replied) is cut at a word boundary with "…".
- A used picker loses its buttons. An unused picker closes after 10 minutes, or when a debate starts in the chat by any path: the message changes to "This one closed, send /debate again". A tap on a closed picker, or during a debate, shows a pop-up and posts nothing. Pickers and the last topic are kept in memory only: a restart forgets them.

### News

`news_feeds` in `config.toml`: a list of `{ name, url }` RSS feeds (CNA latest news, Straits Times Singapore, Straits Times Life). A human message `/news` (or `/news@<one of our bots>`) makes Kaypoh gossip about one headline. The relay, not the model, fetches the feeds (httpx, standard XML parser; the model never picks a URL), merges them and caches them for 30 minutes.

- The relay takes up to 10 headlines that this chat has not seen, newest first, the feeds taking turns. One LLM call: Kaypoh picks the juiciest by number and writes one gossip line. The relay posts `📰 <headline> (<source>)` from the feed, then the line.
- If the call fails, or its answer has no usable number, the relay posts a random one of those headlines with no gossip line.
- `/news <word>` takes only titles with that word; if none match, Kaypoh posts one fixed line (no LLM call). The same when the chat has seen them all. The seen list is kept in memory: a restart forgets it.
- If every feed fails, he posts one fixed line too and the relay logs a warning.
- A `/news` counts as one call toward the group's `daily_call_cap`. Remove `news_feeds` to turn it off. Note: the CNA feed is CNA's general "latest" feed, so it also has world and sport news.

### Ask (web search through the claude CLI)

`/ask <question>` (or `/ask@<our bot> <question>`) is answered by the local `claude` CLI (your subscription) using web search and page fetch only, then Kaypoh retells it in his own voice through the normal provider. Normal chat stays on DeepSeek. Only Kaypoh answers, whichever bot's `@handle` is typed.

- Only the user IDs in `ask_allowed_user_ids` may use it. Anyone else gets one fixed line that names the boss by their Telegram first name (never the @username): taken from the boss's own messages, else looked up once with `getChatMember` and cached, else "boss", with no CLI call and no LLM call. A bare `/ask` from anyone else gets the same line.
- A bare `/ask` (tapped from the "/" menu) from the boss: Kaypoh posts "Ask what? Reply here 👇" and the reply box opens for the boss. Their reply to it runs `/ask` with that text and gets no chat reply; anyone else's reply there is normal chat. The box works once, for 10 minutes; a restart forgets it. As with the topic picker, only Kaypoh's bot sees that the reply answers him, so while his box is open the other bots' copies of the boss's messages wait for his.
- `ask_per_day = 5` across all groups, reset at local midnight. One `/ask` at a time. Over the cap, a second one while running, and CLI failure or timeout (`ask_timeout_s = 90`) each get one fixed in-character line. A failure is logged as a warning (no question text).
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

`python -m kopitiam` runs the package `kopitiam/`: `config.py` (paths, config files, `.env`), `telegram.py`, `llm.py` (provider calls and the reply prompt), `characters.py` (personas, events), `routing.py` (who replies, chains, call caps), `signs.py` (reactions, closed and rate-limit lines), `openers.py` (characters start chats), `state.py` (history, `data/state.json`, memory notes), `ask.py`, `news.py`, `debate.py` and `menu.py` (the commands and the "/" menu), `picker.py` (the topic picker's logic) and `picker_relay.py` (its Telegram side, and typed replies), `ask_box.py` (the "Ask what?" box), `startup.py` (log-in and menus, with retries), `polling.py` (the getUpdates loop), `relay.py` (what each update does; ties it together), `sim/` (the terminal simulator). Tests are in `tests/`, one file per module. The log goes to `logs/` and the saved state to `data/`. Both folders are made at start-up and are gitignored.

## Upgrading

One-time step when moving from the old layout (log and state next to `kopitiam.py`). Stop the relay, then:

```
mkdir -p logs data
mv kopitiam.log* kopitiam.log.stderr logs/ 2>/dev/null
mv state.json* data/ 2>/dev/null
./restart.sh
```

Without this the relay starts with empty history and notes, because it only reads `data/state.json`. The old `kopitiam.py` file is gone; start the relay with `python -m kopitiam` (`restart.sh` does this). If you use launchd, change the last `ProgramArguments` entry to `-m` and `kopitiam` (see above).

## Stats

`python tools/log_stats.py logs/kopitiam.log*` prints counts only (no names, chat ids or message text): messages per group, day and hour, openers and how many a friend answered within 30 minutes, poll openers and how many got a vote, `/news` uses, debates started and finished, and why characters replied. "Poll openers voted", "debates finished" and answers by photo or sticker need log lines the relay writes from this version on.

## Tests

```
.venv/bin/pip install pytest && .venv/bin/python -m pytest
```

They cover mostly the pure logic (who replies, chain cap, budget and rate limit, history, members, saved state, provider choice). No network.
