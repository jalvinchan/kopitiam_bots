"""/debate: parsing, the plan of a debate, and running it. Kaypoh and Ah Lian argue, Auntie hosts and judges."""

import logging
import re
import threading
from dataclasses import dataclass

log = logging.getLogger("kopitiam")

DEBATE_CALLS = 3  # one argument line each and one verdict
MAX_SIDE_CHARS = 60
MIN_TOPIC_CHARS = 3
MAX_TOPIC_CHARS = 200

DEBATE_OPENING = "Okay, {a} says {x}, {b} says {y}. One round, then you all vote. Start!"
DEBATE_OPENING_NO_SIDES = "Okay, {a} says yes, {b} says no. One round, then you all vote. Start!"
DEBATE_OPENING_OPEN = "Okay, {a} and {b} each pick a different answer. One round, then you all vote. Start!"

# "/" splits only with spaces around it ("kopi / teh") or letters on both sides ("kopi/teh", not "24/7")
SIDES_SPLIT = re.compile(r"\s+vs\.?\s+|\s+or\s+|\s+/\s+|(?<=[^\W\d_])/(?=[^\W\d_])", re.IGNORECASE)
LABEL = re.compile(r"^[^\W\d_]+:\s+")  # a leading "word:" label, as in "Lunch: prata or thosai"
WH_WORD = r"(?:who|whom|whose|which|where|what(?!\s+if\b))"
# "Who is better, kopi or teh" and "Kopi or teh, which is better": the options are without the question around them
LEAD_IN = re.compile(r"^(?:if|who|which|what|where)\b[^,:?]*[,:?]\s*", re.IGNORECASE)
TAIL = re.compile(r"[,:;?]\s*(?:who|which|what)\b.*$", re.IGNORECASE)
# a text that still starts like this is a sentence, not a pair: its first "side" would carry the question
ASKS = re.compile(rf"^(?:{WH_WORD}|if|is|are|am|do|does|did|should|can|could|will|would)\b", re.IGNORECASE)
OPEN_QUESTION = re.compile(rf"(?:^|[,:;.?]\s*){WH_WORD}\b|^if\b.*\b(?:who|which|what)\b", re.IGNORECASE)
CHOICE = re.compile(r"\s(?:or|vs\.?)\s(?!(?:not|no)\b)", re.IGNORECASE)
# a question that "yes" or "no" answers: it starts with such a verb, or ends with "or not" or "worth it?"
YES_NO = re.compile(
    r"^(?:is|are|am|was|were|do|does|did|has|have|should|can|could|will|would|must)(?:n't)?\b"
    r"|\bor (?:not|no)[?.!]*$|\bworth it\?$",
    re.IGNORECASE,
)


def parse_debate(text, usernames):
    """Topic of a '/debate <topic>' message (also '/debate@<one of our bots> <topic>').

    Returns "" for a bare '/debate' with no topic, and None when the text is not a debate command."""
    m = re.match(r"/debate(?:@(\w+))?(?:\s+(\S.*))?$", text.strip(), re.IGNORECASE | re.DOTALL)
    if not m or (m.group(1) and m.group(1).lower() not in {u.lower() for u in usernames}):
        return None
    return clean_topic(m.group(2) or "")


def clean_topic(text):
    """One line, at most MAX_TOPIC_CHARS: a longer one is cut at a word boundary and ends with "…"."""
    topic = " ".join(text.split())
    if len(topic) <= MAX_TOPIC_CHARS:
        return topic
    head = topic[:MAX_TOPIC_CHARS]
    cut = head.rfind(" ")  # the last word may be half a word
    return (head[:cut] if cut > 0 else head[:-1]) + "…"  # one huge word: cut inside it


def is_topic(topic):
    """False for a typed reply too small to debate, such as "??" or "ok"."""
    return len(topic) >= MIN_TOPIC_CHARS and any(c.isalnum() for c in topic)


def split_options(topic):
    """The options a topic names, without the label or question around them. [] when it still reads as a sentence."""
    options = TAIL.sub("", LEAD_IN.sub("", LABEL.sub("", topic)))
    if ASKS.match(options):
        return []
    parts = [p.strip(" ?!.,") for p in SIDES_SPLIT.split(options)]
    if len(parts) < 2 or not all(parts) or parts[-1].lower() in ("not", "no"):  # "worth it or not" is a yes/no topic
        return []
    return [option for part in parts for option in re.split(r",\s+", part)]  # "prata, thosai or naan"


def parse_sides(topic):
    """('kopi', 'teh') for 'kopi vs teh' (also 'or' and '/'), or None when the topic does not name two clear sides."""
    options = split_options(topic)
    if len(options) != 2 or any(len(option) > MAX_SIDE_CHARS for option in options):
        return None
    return options[0], options[1]


def is_open_question(topic):
    """True when "yes" and "no" do not answer the topic: "who ...", "which ...", "is it X or Y", three or more options."""
    plain = LABEL.sub("", topic)
    return bool(OPEN_QUESTION.search(plain) or (ASKS.match(plain) and CHOICE.search(plain)) or len(split_options(topic)) > 2)


def is_yes_no(topic):
    """True only for a clear yes/no question. A statement or "pineapple on pizza" is not one."""
    return not is_open_question(topic) and bool(YES_NO.search(LABEL.sub("", topic)))


@dataclass
class DebatePlan:
    opening: str  # Auntie's fixed opening line
    turns: list  # [(bot, instruction)] for Kaypoh and Ah Lian, in order
    verdict: tuple  # (bot, instruction) for Auntie
    poll: tuple  # (question, options): every debate ends with one


def turn_instruction(topic, side, first):
    follow = "Open with your case." if first else "Answer the other one's last line."
    return (
        f"We are in a debate on this topic: {topic}. Your side: {side}. You each speak only once. "
        f"{follow} Argue only your own side, never the other one. Keep it to one or two short lines."
    )


def as_question(topic):
    """The topic as a poll question: first letter capital, a "?" unless it already ends a sentence."""
    question = topic[:1].upper() + topic[1:]
    return question if question.endswith(("?", ".", "!", "…")) else question + "?"


def who_answered_better(topic, a, b):
    """The poll for a topic with no options of its own: the two characters."""
    return f"Who answered better: {topic}", [a.name, b.name]


def build_plan(topic, kaypoh, ahlian, auntie, rng):
    """The whole debate as data. A coin toss decides which of Kaypoh and Ah Lian takes which side,
    or, for an open question, who answers first."""
    pair = [kaypoh, ahlian]
    rng.shuffle(pair)
    a, b = pair  # a takes the first side (or "yes", or speaks first on an open question), b the other
    speakers = (kaypoh, ahlian)
    sides = parse_sides(topic)
    if sides:
        x, y = sides
        side_text = {a.id: f'"{x}" (the other one has "{y}")', b.id: f'"{y}" (the other one has "{x}")'}
        opening = DEBATE_OPENING.format(a=a.name, b=b.name, x=x, y=y)
        pair_text = f"{a.name} had {x}, {b.name} had {y}"
        poll = (as_question(f"{x} or {y}"), [x, y])
    elif is_open_question(topic):  # no fixed sides: the second speaker has seen the first one's answer
        keep = "name it"
        side_text = {
            a.id: f"one answer of your own to the question ({keep})",
            b.id: f"a different answer from {a.name}'s, never the same one ({keep})",
        }
        speakers = (a, b)
        opening = DEBATE_OPENING_OPEN.format(a=a.name, b=b.name)
        pair_text = f"{a.name} and {b.name} each argued their own answer"
        poll = who_answered_better(topic, a, b)  # their answers are not known yet
    else:
        side_text = {a.id: f'FOR "{topic}"', b.id: f'AGAINST "{topic}"'}
        opening = DEBATE_OPENING_NO_SIDES.format(a=a.name, b=b.name)
        pair_text = f"{a.name} was for it, {b.name} was against it"
        poll = (as_question(topic), ["Yes", "No"]) if is_yes_no(topic) else who_answered_better(topic, a, b)
    turns = [(bot, turn_instruction(topic, side_text[bot.id], first=i == 0)) for i, bot in enumerate(speakers)]
    verdict = (
        auntie,
        f"You are the host and judge of the debate on: {topic}. {pair_text}. "
        "Judge only the arguments made since your opening line for this debate. Who won earlier debates does not count: "
        "favour neither by habit. Say who argued better, or call a draw. One or two short lines, in character.",
    )
    return DebatePlan(opening, turns, verdict, poll)


class DebateMixin:
    """Relay methods for /debate."""

    def start_debate(self, chat_id, topic):
        """Called with the lock held. Auntie opens a debate and it runs in its own thread, or she says one fixed line."""
        auntie = self.auntie
        if self.budget.is_closed(chat_id):
            self.say_fixed(auntie, chat_id, auntie.closed_line)
        elif chat_id in self.debating:
            self.say_fixed(auntie, chat_id, auntie.busy_line)
        elif self.budget.remaining(chat_id) < DEBATE_CALLS:
            self.say_fixed(auntie, chat_id, auntie.refuse_line)
        else:
            self.debating.add(chat_id)
            self.last_topic[chat_id] = topic  # the picker does not suggest it again
            self.close_other_pickers(chat_id)
            plan = build_plan(topic, self.kaypoh, self.ahlian, auntie, self.rng)
            log.info("Chat %s | debate starts: %r", chat_id, topic)
            self.say_fixed(auntie, chat_id, plan.opening)
            threading.Thread(target=self.run_debate, args=(chat_id, plan), daemon=True).start()

    def run_debate(self, chat_id, plan):
        """Two argument lines, then Auntie's verdict and her poll (the poll only if the verdict was posted).
        If the cap comes midway, Auntie says her closed line. Takes the lock one line at a time so chat goes on."""
        try:
            verdict_text = None
            for bot, instruction in plan.turns + [plan.verdict]:
                with self.lock:
                    if self.budget.is_closed(chat_id):
                        self.say_fixed(self.auntie, chat_id, self.auntie.closed_line)
                        return  # no more lines, and no poll without a verdict
                    text = self.reply(bot, chat_id, instruction, direct=True)
                    if (bot, instruction) == plan.verdict:
                        verdict_text = text
            if verdict_text:
                log.info("Chat %s | debate finished", chat_id)  # tools/log_stats.py counts this line
                with self.lock:
                    self.send_poll(self.auntie, chat_id, *plan.poll)
        except Exception as e:
            log.warning("Debate error: %s", type(e).__name__)
        finally:
            self.debating.discard(chat_id)
