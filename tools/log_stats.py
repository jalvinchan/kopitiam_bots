"""Counts-only stats from Kopitiam logs: no names, ids or message text in the output."""
import re, sys, collections as C
from datetime import datetime
BOTS = {"Kaypoh", "Auntie", "Ah Lian"}
LINE = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d):(\d\d):(\d\d),\d+ (.*)$")
CHAT = re.compile(r"^Chat (-?\d+) \| (.*)$")
groups, days, hours = {}, C.Counter(), C.Counter()
human = C.Counter(); botmsg = C.Counter(); per_bot = C.Counter(); senders = C.defaultdict(set)
hlen, blen = [], []; events = C.Counter(); reasons = C.Counter()
last_bot = {}; human_after_bot = 0; human_total = 0
def g(cid): return groups.setdefault(cid, f"Group {len(groups)+1}")
lines = []
for p in sys.argv[1:]:
    lines += open(p, errors="replace").read().splitlines()
lines.sort()
for ln in lines:
    m = LINE.match(ln)
    if not m: continue
    day, hh, rest = m[1], int(m[2]), m[5]
    ts = datetime.strptime(f"{m[1]} {m[2]}:{m[3]}:{m[4]}", "%Y-%m-%d %H:%M:%S")
    if rest.startswith("Reply decision:"):
        r = re.search(r"\((.*)\)$", rest); reasons[re.sub(r"\d+", "N", r[1]) if r else "?"] += 1; continue
    c = CHAT.match(rest)
    if not c: continue
    grp, body = g(c[1]), c[2]
    for key, pat in [("reaction", r" reacts "), ("bot starts a chat", r" starts a chat$"), ("poll", r" poll: "),
                     ("debate", r"^debate starts"), ("debate picker tap", r"taps the debate picker"),
                     ("/ask", r"^ask starts"), ("notes updated", r"updated its notes")]:
        if re.search(pat, body): events[(grp, key)] += 1; break
    else:
        mm = re.match(r"^(.+?): (['\"])(.*)\2$", body)
        if not mm: continue
        name, text = mm[1], mm[3]
        days[(grp, day)] += 1
        if name in BOTS:
            botmsg[grp] += 1; per_bot[(grp, name)] += 1; blen.append(len(text)); last_bot[grp] = ts
        else:
            human[grp] += 1; senders[grp].add(name); hlen.append(len(text)); hours[(grp, hh)] += 1
            human_total += 1
            if grp in last_bot and (ts - last_bot[grp]).total_seconds() < 600: human_after_bot += 1
avg = lambda xs: round(sum(xs)/len(xs)) if xs else 0
print("# Kopitiam log stats (counts only; group and person names removed)\n")
print(f"Log span: {min(d for _, d in days)} to {max(d for _, d in days)}\n" if days else "No chat lines.\n")
for grp in groups.values():
    print(f"## {grp}\n- Human messages: {human[grp]} from {len(senders[grp])} different people")
    print(f"- Bot messages: {botmsg[grp]} (" + ", ".join(f"{b} {per_bot[(grp,b)]}" for b in sorted(BOTS)) + ")")
    print("- Events: " + (", ".join(f"{k} {v}" for (gg, k), v in sorted(events.items()) if gg == grp) or "none"))
    print("- Messages per day: " + ", ".join(f"{d[5:]} {n}" for (gg, d), n in sorted(days.items()) if gg == grp))
    print("- Human messages by hour: " + ", ".join(f"{h:02d}h {n}" for (gg, h), n in sorted(hours.items()) if gg == grp) + "\n")
print(f"## All groups\n- Average length: human {avg(hlen)} chars, bot {avg(blen)} chars")
print(f"- Human messages within 10 min after a bot message: {human_after_bot} of {human_total}")
print("- Why bots replied (reason counts): " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()))
