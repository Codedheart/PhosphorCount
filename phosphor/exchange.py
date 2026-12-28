"""Kill times typed by hand, and timers as text for the clipboard. No Tk and no network here.

The text is meant to be read by people first, and every line stands on its own:

    Phosphor Count: 3 timers, Dec 28 2026, 4:52 PM (UTC-5)
    Mushmom Ch. 12: killed 4:34:10 PM, up at 5:54:10 PM
    Mushmom Ch. 40: not started
    Shade Ch. 3: killed 3:20:00 PM, up at 4:40:00 PM

The first line carries the date and time zone, so it reads correctly on a PC in another zone.
Times are always "the last time the clock said that"; kills more than a day old carry a date.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo

from . import bosses
from .timers import CH_MAX, CH_MIN, Board

DAY = 86400
GRACE_SEC = 90          # a time this far ahead counts as "just now" (clocks and wall clocks differ)
YESTERDAY_SEC = 12 * 3600   # typed times reach back past midnight, but no further than this
MAX_TEXT, MAX_LINES = 60000, 1000
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass(frozen=True)
class Row:
    """One timer on its way in or out. killed_at is in this PC's clock; None = not started."""
    boss: str
    channel: int
    killed_at: float | None
    duration: float


# ----------------------------------------------------------------- clock times
_CLOCK = re.compile(r"(\d{1,2})(?:[:.](\d{2})(?:[:.](\d{2}))?)?\s*([ap])?\.?(?:m\b\.?)?", re.I)


def parse_clock(text: str) -> list[tuple[int, int, int]] | None:
    """'4:34 PM', '4:34pm', '16:34', '434p', '4 PM' -> the times of day it can mean.

    Without AM/PM, '4:34' can be morning or afternoon, so both are returned.
    """
    text = (text or "").strip()
    m = re.fullmatch(r"(\d{1,2})(\d{2})(\D.*)?", text)
    if m and not (m[3] or "").strip().startswith((":", ".")):
        text = f"{m[1]}:{m[2]}{m[3] or ''}"          # 434 / 1634 / 434 pm
    m = _CLOCK.fullmatch(text)
    if not m or (m[2] is None and m[4] is None):      # a bare "4" is more likely a slip
        return None
    h, mi, s = int(m[1]), int(m[2] or 0), int(m[3] or 0)
    if mi > 59 or s > 59 or h > 23:
        return None
    if m[4]:
        if not 1 <= h <= 12:
            return [(h, mi, s)] if h > 12 and m[4].lower() == "p" else None     # "16:34 PM" is clear enough
        return [(h % 12 + (12 if m[4].lower() == "p" else 0), mi, s)]
    if h > 12 or h == 0:
        return [(h, mi, s)]
    return [(h % 12, mi, s), (h % 12 + 12, mi, s)]


def _at(day, hms, tz: tzinfo | None) -> float:
    return datetime(day.year, day.month, day.day, *hms, tzinfo=tz).timestamp()


def _last_time(options, now: float, tz: tzinfo | None) -> tuple[float, bool]:
    """(when the clock last showed one of these, whether that was today)."""
    today = datetime.fromtimestamp(now, tz).date()
    best = None
    for back in (0, 1):
        for hms in options:
            ts = _at(today - timedelta(days=back), hms, tz)
            if ts <= now + GRACE_SEC and (best is None or ts > best[0]):
                best = (ts, back == 0)
    return min(best[0], now), best[1]


def resolve_kill(text: str, now: float, tz: tzinfo | None = None) -> tuple[float | None, str]:
    """A typed kill time -> (seconds since the epoch, '') or (None, what's wrong with it).

    ``tz`` None means this PC's own time zone.
    """
    options = parse_clock(text)
    if options is None:
        return None, "TIME LIKE 4:34 PM"
    ts, today = _last_time(options, now, tz)
    if not today and now - ts > YESTERDAY_SEC:
        return None, "THAT'S LATER TODAY"
    return ts, ""


def fmt_time(ts: float, tz: tzinfo | None = None, seconds: bool = False) -> str:
    """4:34 PM, whatever the system's language is."""
    d = datetime.fromtimestamp(ts, tz)
    sec = f":{d.second:02d}" if seconds else ""
    return f"{d.hour % 12 or 12}:{d.minute:02d}{sec} {'PM' if d.hour >= 12 else 'AM'}"


# --------------------------------------------------------------------- export
def _local_zone(now: float) -> timezone:
    return timezone(datetime.fromtimestamp(now).astimezone().utcoffset())


def _zone_name(tz: timezone) -> str:
    mins = round(tz.utcoffset(None).total_seconds() / 60)
    h, m = divmod(abs(mins), 60)
    return f"UTC{'-' if mins < 0 else '+'}{h}" + (f":{m:02d}" if m else "")


def _date(d: datetime) -> str:
    return f"{MONTHS[d.month - 1]} {d.day} {d.year}"


def to_text(rows: list[Row], now: float, tz: timezone | None = None) -> str:
    tz = tz or _local_zone(now)
    n = len(rows)
    out = [f"Phosphor Count: {n} timer{'s' if n != 1 else ''}, {_date(datetime.fromtimestamp(now, tz))}, "
           f"{fmt_time(now, tz)} ({_zone_name(tz)})"]
    for r in sorted(rows, key=lambda r: (bosses.IDS.index(r.boss), r.channel)):
        who = f"{bosses.NAMES[r.boss]} Ch. {r.channel}: "
        if r.killed_at is None:
            out.append(who + "not started")
            continue
        k = int(r.killed_at)
        # the reader takes "the last time the clock said that", so older kills need their date
        date = _date(datetime.fromtimestamp(k, tz)) + " " if now - k > DAY - 3600 else ""
        out.append(f"{who}killed {date}{fmt_time(k, tz, True)}, up at {fmt_time(k + round(r.duration), tz, True)}")
    return "\n".join(out)


# --------------------------------------------------------------------- import
_T = r"\d{1,2}[:.]\d{2}(?:[:.]\d{2})?(?:\s*[ap]\.?(?:m\b\.?)?)?(?![\d:])"
_D = r"[A-Za-z]{3} \d{1,2} \d{4}"
_HEADER = re.compile(rf"Phosphor Count:\s*(\d+) timers?, ({_D}), ({_T}) \(UTC([+-]\d{{1,2}})(?::(\d\d))?\)", re.I)
_CHANNEL = re.compile(r"\bch(?:annel|an)?\.?\s*#?\s*(\d+)", re.I)
_LEADING = re.compile(r"^\W*(\d{1,3})(?!\d|[:.]\d)")
_KILLED = re.compile(rf"(?:({_D})\s+)?({_T})", re.I)
_UP = re.compile(r"\bup\b(?:\s+at)?\s*(.*)$", re.I)
_NAMES = sorted([(n.lower(), b) for b, n in bosses.BOSSES] + [(s.lower(), b) for b, s in bosses.SHORT.items()],
                key=lambda p: -len(p[0]))        # "zombie mushmom" before "mushmom"


@dataclass
class Parsed:
    rows: list[Row] = field(default_factory=list)
    bad: list[str] = field(default_factory=list)     # lines that look like timers but aren't complete
    has_zone: bool = False                           # the first line was there
    expected: int = 0                                # how many timers it promised

    @property
    def missing(self) -> int:
        """Timers the first line promised that aren't in the text at all."""
        return max(0, self.expected - len(self.rows) - len(self.bad))


def _split_boss(line: str) -> tuple[str | None, str]:
    low = line.lower()
    for name, b in _NAMES:
        i = low.find(name)
        if i >= 0:
            return b, line[:i] + " " + line[i + len(name):]
    return None, line


def _split_channel(rest: str) -> tuple[int | None, bool, str]:
    """(channel, was it written as 'Ch.', what's left of the line)."""
    m = _CHANNEL.search(rest)
    if m:
        return int(m[1]), True, rest[m.end():]
    if re.search(r"\bch\b", rest, re.I):
        return None, True, rest
    m = _LEADING.match(rest)
    return (int(m[1]), False, rest[m.end():]) if m else (None, False, rest)


def _parse_date(text: str):
    mon, day, year = text.split()
    try:
        return datetime(int(year), MONTHS.index(mon.title()) + 1, int(day)).date()
    except ValueError:
        return None


def notes(text: str) -> list[tuple[str | None, str, str]]:
    """Lines somebody jotted down ('25 4:34 PM', 'Shade ch 3 - 4:50') -> (boss, channel, time) as typed."""
    out = []
    for line in text[:MAX_TEXT].splitlines()[:MAX_LINES]:
        if not line.strip():
            continue
        boss, rest = _split_boss(line)
        ch, _said, rest = _split_channel(rest)
        m = _KILLED.search(rest)
        t = m[2] if m else rest.strip(" \t-:,")
        if boss or ch is not None or m:
            out.append((boss, "" if ch is None else str(ch), t.strip()))
    return out


def from_text(text: str, now: float, default_boss: str, respawn, tz: tzinfo | None = None) -> Parsed:
    """Read timers back out of text. Anything that isn't about a timer is ignored; a line that is
    about one but can't be used is listed in ``bad``. ``respawn(boss)`` gives the respawn seconds for
    lines that only say when it died."""
    p = Parsed()
    ref = now
    found: dict[tuple[str, int], Row] = {}
    for line in (text or "")[:MAX_TEXT].splitlines()[:MAX_LINES]:
        line = line.strip().strip("`>*").strip()
        if not line:
            continue
        m = _HEADER.search(line)
        if m:
            day, clock = _parse_date(m[2]), parse_clock(m[3])
            if day and clock:
                mins = int(m[4][1:]) * 60 + int(m[5] or 0)
                if mins < 24 * 60:
                    tz = timezone(timedelta(minutes=-mins if m[4][0] == "-" else mins))
                    # it only says the minute; count up to the end of it
                    ref = min(now, _at(day, clock[0], tz) + 59)
                    p.has_zone, p.expected = True, p.expected + int(m[1])
            continue
        boss, rest = _split_boss(line)
        ch, said, rest = _split_channel(rest)
        kill = _KILLED.search(rest)
        if not (said or boss or (ch is not None and kill)):
            continue                                   # chatter, not a timer
        boss = boss or default_boss
        row = None
        if ch is not None and CH_MIN <= ch <= CH_MAX:
            if re.search(r"\bnot started\b", rest, re.I):
                row = Row(boss, ch, None, float(respawn(boss)))
            else:
                row = _running(boss, ch, rest, ref, now, respawn, tz, p.has_zone)
        if row is None:
            p.bad.append(line)
            continue
        old = found.get((boss, ch))
        if old is not None:
            p.expected -= 1
        if old is None or (row.killed_at or 0) > (old.killed_at or 0):       # listed twice: newest kill
            found[(boss, ch)] = row
    p.rows = list(found.values())
    return p


def _running(boss, ch, rest, ref, now, respawn, tz, strict) -> Row | None:
    up = _UP.search(rest)
    kill = _KILLED.search(rest[:up.start()] if up else rest)
    if not kill:
        return None
    clock = parse_clock(kill[2])
    # our own text always says AM or PM; without it the line was cut short
    if clock is None or (strict and len(clock) > 1):
        return None
    if kill[1]:
        day = _parse_date(kill[1])
        if day is None:
            return None
        killed = _at(day, clock[0], tz)
        if killed > now + GRACE_SEC:
            return None
    else:
        killed, _today = _last_time(clock, ref, tz)
    duration = float(respawn(boss))
    if up:
        ends = re.match(_T, up[1], re.I)
        clock = parse_clock(ends[0]) if ends else None
        if clock is None or (strict and len(clock) > 1):
            return None
        start = datetime.fromtimestamp(killed, tz)
        secs = [((h * 3600 + m * 60 + s) - (start.hour * 3600 + start.minute * 60 + start.second)) % DAY or DAY
                for h, m, s in clock]
        duration = float(max(60, min(secs)))
    return Row(boss, ch, min(killed, now), duration)


# ---------------------------------------------------------------------- merge
@dataclass
class Plan:
    """What importing would do to the lists you already have."""
    new: list[Row] = field(default_factory=list)          # nothing of yours is in the way
    conflicts: list[Row] = field(default_factory=list)    # you have a different time running there
    same: list[Row] = field(default_factory=list)         # nothing to do


def plan(rows: list[Row], boards: dict[str, Board], offset: float = 0.0) -> Plan:
    """``offset``: the boards' clock minus this PC's (a group's lists run on the server's clock)."""
    p = Plan()
    for r in rows:
        mine = boards[r.boss].owner_of(r.channel)
        if mine is None:
            p.new.append(r)
        elif r.killed_at is None:
            p.same.append(r)                              # nothing it could add to yours
        elif not mine.running:
            p.new.append(r)                               # your row is there but was never started
        elif abs(r.killed_at + offset - mine.killed_at) < 2 and abs(r.duration - mine.duration) < 1:
            p.same.append(r)
        else:
            p.conflicts.append(r)
    return p


def apply(rows: list[Row], boards: dict[str, Board], offset: float = 0.0) -> list[int]:
    """Put these timers on the boards, replacing what's on their channels. Returns the rows' uids."""
    uids = []
    for r in rows:
        t = boards[r.boss].owner_of(r.channel)
        if t is None:
            t = boards[r.boss].add()
            t.channel, t.fresh = r.channel, False
        t.killed_at = None if r.killed_at is None else r.killed_at + offset
        t.duration = float(r.duration)
        uids.append(t.uid)
    return uids
