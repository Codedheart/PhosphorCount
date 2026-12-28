from datetime import datetime, timedelta, timezone

import pytest

from phosphor import exchange
from phosphor.exchange import Row, from_text, notes, parse_clock, plan, resolve_kill, to_text
from phosphor.timers import Board

EST, PST = timezone(timedelta(hours=-5)), timezone(timedelta(hours=-8))
IST = timezone(timedelta(hours=5, minutes=30))


def at(h, m, s=0, day=28, tz=EST):
    return datetime(2026, 12, day, h, m, s, tzinfo=tz).timestamp()


NOW = at(16, 52, 40)


def read(text, now=NOW, tz=EST):
    return from_text(text, now, "mm", lambda b: 4800, tz)


@pytest.mark.parametrize("text, want", [
    ("4:34 PM", [(16, 34, 0)]), ("4:34pm", [(16, 34, 0)]), ("4:34 p.m.", [(16, 34, 0)]), ("4:34p", [(16, 34, 0)]),
    ("434 pm", [(16, 34, 0)]), ("4.34 PM", [(16, 34, 0)]), ("4 PM", [(16, 0, 0)]), ("16:34", [(16, 34, 0)]),
    ("1634", [(16, 34, 0)]), ("12:05 AM", [(0, 5, 0)]), ("12:05 PM", [(12, 5, 0)]), ("4:34:10 PM", [(16, 34, 10)]),
    ("4:34", [(4, 34, 0), (16, 34, 0)]), ("12:05", [(0, 5, 0), (12, 5, 0)]), ("0:05", [(0, 5, 0)]),
    ("", None), ("4", None), ("4:3", None), ("4:60 PM", None), ("25:00", None), ("soon", None), ("0:05 PM", None)])
def test_parse_clock(text, want):
    assert parse_clock(text) == want


def test_typed_kill_time_is_the_last_time_the_clock_said_that():
    assert resolve_kill("4:34 PM", NOW, EST) == (at(16, 34), "")
    assert resolve_kill("4:34", NOW, EST) == (at(16, 34), "")            # this afternoon, not this morning
    assert resolve_kill("9:15", NOW, EST) == (at(9, 15), "")             # 9:15 PM hasn't happened yet
    assert resolve_kill("16:34", NOW, EST) == (at(16, 34), "")
    # just after midnight, 11:50 PM was yesterday
    assert resolve_kill("11:50 PM", at(0, 10), EST) == (at(23, 50, day=27), "")
    # the written time can be a little ahead of this PC's clock
    assert resolve_kill("4:53 PM", NOW, EST) == (NOW, "")
    assert resolve_kill("6:00 PM", NOW, EST) == (None, "THAT'S LATER TODAY")
    assert resolve_kill("nope", NOW, EST)[0] is None


def test_text_is_readable_and_survives_the_trip():
    rows = [Row("sh", 3, at(15, 20), 4800.0), Row("mm", 12, at(16, 34, 10), 4800.0), Row("mm", 40, None, 4800.0)]
    text = to_text(rows, NOW, EST)
    assert text.splitlines() == [
        "Phosphor Count: 3 timers, Dec 28 2026, 4:52 PM (UTC-5)",
        "Mushmom Ch. 12: killed 4:34:10 PM, up at 5:54:10 PM",
        "Mushmom Ch. 40: not started",
        "Shade Ch. 3: killed 3:20:00 PM, up at 4:40:00 PM"]
    for reader in (EST, PST, IST):                         # same moments, wherever it's read
        p = read(text, NOW + 300, reader)
        assert sorted(p.rows, key=lambda r: r.channel) == sorted(rows, key=lambda r: r.channel)
        assert p.has_zone and not p.bad and not p.missing


@pytest.mark.parametrize("tz", [EST, IST, timezone.utc])
def test_round_trip_over_midnight_old_kills_and_other_respawns(tz):
    now = at(0, 5, 20)
    rows = [Row("zm", 1, now - 1, 60.0), Row("zm", 2, now - 1200, 10800.0), Row("kc", 100, now - 82000, 4800.0),
            Row("rm", 0, now - 86390, 4800.0), Row("st", 9, now - 5 * 86400, 2700.0), Row("st", 10, now - 50, 86400.0)]
    p = read(to_text(rows, now, tz), now + 40000, PST)
    assert {(r.boss, r.channel): (r.killed_at, r.duration) for r in p.rows} == \
           {(r.boss, r.channel): (r.killed_at, r.duration) for r in rows}


def test_incomplete_lines_are_reported_not_guessed():
    text = to_text([Row("mm", c, at(16, 0 + c), 4800.0) for c in (1, 2, 3, 4)], NOW, EST).splitlines()
    text[2] = "Mushmom Ch. 2: killed"
    text[4] = text[4][:-8]                                 # cut off in the middle of "up at"
    p = read("\n".join(["hey here you go", "", *text, "Mushmom Ch. 140: killed 4:00:00 PM, up at 5:20:00 PM"]))
    assert [r.channel for r in p.rows] == [1, 3]
    assert p.bad[:2] == ["Mushmom Ch. 2: killed", text[4]] and len(p.bad) == 3
    # whole lines missing: the first line says how many there should be
    p = read("\n".join(text[:2]))
    assert len(p.rows) == 1 and p.missing == 3


def test_a_line_without_the_header_uses_my_time_zone_and_respawn():
    p = read("Shade ch 7 killed 4:34 PM\n12 people are here\n> 25 4:40pm\nch12 - 4:41")
    assert [(r.boss, r.channel, r.killed_at, r.duration) for r in p.rows] == [
        ("sh", 7, at(16, 34), 4800), ("mm", 25, at(16, 40), 4800), ("mm", 12, at(16, 41), 4800)]
    assert not p.has_zone and not p.bad


def test_not_timers():
    for text in ("", "hello", "https://example.com/12", "Shade", "Shade Ch. 25 is ready in 12 minutes.", "\0" * 50):
        assert not read(text).rows
    assert read("Shade Ch. 25 is ready in 12 minutes.").bad      # it's about a timer, so say why it's not there


def test_listed_twice_keeps_the_newest_kill():
    p = read(to_text([Row("mm", 5, at(16, 0), 4800.0), Row("mm", 5, at(16, 30), 4800.0)], NOW, EST))
    assert [r.killed_at for r in p.rows] == [at(16, 30)] and not p.missing


def test_notes():
    assert notes("25 4:34 PM\n\nShade ch 3 - 4:50\nch. 7\nZombie Mushmom 12: 1634") == [
        (None, "25", "4:34 PM"), ("sh", "3", "4:50"), (None, "7", ""), ("zm", "12", "1634")]


def test_plan_and_apply():
    boards = {b: Board() for b in ("mm", "sh")}
    exchange.apply([Row("mm", 1, NOW - 100, 4800.0), Row("mm", 2, NOW - 200, 4800.0), Row("mm", 3, None, 4800.0),
                    Row("mm", 9, NOW, 4800.0)], boards, offset=50)
    boards["mm"].add()                                     # a new row with no channel yet isn't in the way
    rows = [Row("mm", 1, NOW - 100.5, 4800.0), Row("mm", 2, NOW - 900, 4800.0), Row("mm", 3, NOW - 5, 4800.0),
            Row("mm", 0, NOW, 4800.0), Row("sh", 2, NOW - 900, 4800.0), Row("mm", 9, None, 4800.0)]
    p = plan(rows, boards, offset=50)
    assert [(r.boss, r.channel) for r in p.new] == [("mm", 3), ("mm", 0), ("sh", 2)]
    assert [r.channel for r in p.conflicts] == [2] and [r.channel for r in p.same] == [1, 9]
    uid = boards["mm"].owner_of(2).uid
    exchange.apply(p.new + p.conflicts, boards, offset=50)
    t = boards["mm"].owner_of(2)
    assert t.uid == uid and t.killed_at == NOW - 850 and len(boards["mm"].timers) == 6
