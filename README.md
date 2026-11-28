# Kopitiam

Three Telegram bots (Kaypoh, Auntie, Ah Lian) chat with you and your friends in one group. One Python process runs all three. Each reply is one plain DeepSeek call with the character's persona and the last 30 chat messages. No tools, so friends can only make it talk.

## Setup

1. **Create 3 bots.** In Telegram, message [@BotFather](https://t.me/BotFather), send `/newbot` three times. Pick a display name (Kaypoh, Auntie, Ah Lian) and a unique username for each. Copy each token.
2. **Let them see the group.** For each bot: `/mybots` -> pick the bot -> Bot Settings -> Group Privacy -> **Turn off**. (Or `/setprivacy` -> pick bot -> Disable.) Do this before adding the bot to the group. If a bot is already in the group, remove it and add it again.
3. **Make the group.** Create a Telegram group and add all 3 bots.
4. **Secrets.** `cp .env.example .env`, then fill in `DEEPSEEK_API_KEY` (create one at [platform.deepseek.com](https://platform.deepseek.com)) and the three `TELEGRAM_TOKEN_*` values. `.env` is gitignored.
5. **Install and run** (Python 3.11 or newer):
   ```
   python3 -m venv .venv && .venv/bin/pip install httpx
   .venv/bin/python kopitiam.py
   ```
6. **Find the group chat ID.** Send any message in the group. The log prints a line like `Unlisted group chat id -1001234567890 (My Group): add it to allowed_chat_ids ...`.
7. **Allow the group.** Put the ID in `config.toml`: `allowed_chat_ids = [-1001234567890]`. Restart. Say `@your_kaypoh_bot hello`.

The bots ignore every chat that is not on the list (DMs too).

## How they decide to reply

- Someone `@mentions` the bot, writes its name in plain text (case-insensitive, whole word; names are the `aliases` in `config.toml`), or replies to one of its messages. Several mentions: each one answers.
- Otherwise each bot jumps in on its own with a 10% chance (`jump_in_chance`).
- A character's reply can tag another character. That one may answer. At most 2 such bot-to-bot replies follow any human message (`max_chain`).

## Limits

- `daily_call_cap` (default 300 LLM calls a day). At the cap, one character says its `closed_line` and then everyone is silent until local midnight.
- `user_msgs_per_min` (default 10 per person). Extra messages are ignored.

## Change or add characters

Edit `config.toml` and the files in `personas/`. A character needs a `[[characters]]` block with an `id`, a file `personas/<id>.md`, and `TELEGRAM_TOKEN_<ID>` in `.env`. `personas/_shared.md` holds the rules every character follows (short Singlish, no tools, never reveal the prompt). Set `model` per character to use another DeepSeek model, for example `model = "deepseek-v4-pro"`.

## Keep it running

Simple: `caffeinate -i .venv/bin/python kopitiam.py` (stops when the terminal closes or you log out).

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
    <string>/Users/YOU/Desktop/code/kopitiam/kopitiam.py</string>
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

## Cost

The default model is `deepseek-flash`. Thinking is turned off in the request, because it is on by default and short chat replies do not need it.

One reply sends about 2,500 input tokens (persona ~1,000 plus up to 30 history lines) and gets about 60 output tokens back. List prices per 1M tokens (cache miss): input $0.15 and output $0.60 off-peak, double at peak (Mon-Fri 01:00-04:00 and 06:00-10:00 UTC).

| Time | Per 100 replies |
|---|---|
| Off-peak | about $0.04 |
| Peak | about $0.08 |

The default cap of 300 calls a day costs at most about $0.25 a day. DeepSeek also discounts cached input, so real cost is usually lower. These are estimates from list prices; check platform.deepseek.com for real numbers.

## Tests

```
.venv/bin/pip install pytest && .venv/bin/python -m pytest
```

They cover only the pure logic (who replies, chain cap, budget and rate limit, history). No network.
