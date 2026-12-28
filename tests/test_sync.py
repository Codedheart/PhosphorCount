import queue
import time

import pytest

from phosphor import sync
from phosphor.sync import Session, SyncError, apply_event, timers_from_room
from tests.fake_rtdb import FakeRTDB


@pytest.fixture
def server():
    s = FakeRTDB(skew_sec=90.0)        # server clock 90 s ahead of this PC
    yield s
    s.close()


def wait_for(q, pred, timeout=5.0):
    """Pull messages until pred(msg) is true; returns that message."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            msg = q.get(timeout=0.1)
        except queue.Empty:
            continue
        if pred(msg):
            return msg
    raise AssertionError("timed out waiting for message")


def state_where(q, sess, pred, boss="mm"):
    """Wait for a room state where pred(that boss's {channel: (killed_at, duration)}) holds."""
    return wait_for(q, lambda m: m[0] == "state" and m[1] is sess and pred(timers_from_room(m[2])[boss]))[2]


def test_codes():
    c = sync.new_code()
    assert sync.CODE_RE.match(c) and not set(c) & set("IO01")
    assert sync.normalize_code(" k7q-x9p ") == "K7QX9P"
    assert sync.normalize_code("K7QX9") is None and sync.normalize_code("K7QX0P") is None


def test_apply_event_put_and_patch():
    t = apply_event(None, "/", {"created": 1, "timers": {"ch5": {"channel": 5, "duration": 60}}}, False)
    t = apply_event(t, "/timers/ch5", {"killed_at": 99}, True)
    assert t["timers"]["ch5"] == {"channel": 5, "duration": 60, "killed_at": 99}
    t = apply_event(t, "/", {"timers/ch7/channel": 7, "timers/ch5": None}, True)
    assert t == {"created": 1, "timers": {"ch7": {"channel": 7}}}
    assert apply_event(t, "/", None, False) is None


def test_host_join_and_sync_between_two_players(server):
    qa, qb = queue.Queue(), queue.Queue()
    a = Session.host(server.url, qa.put)
    a.measure_offset()
    assert abs(a.offset - 90) < 2, a.offset           # learned the server's clock
    b = Session.join(server.url, a.code, qb.put)
    assert abs(b.offset - 90) < 2
    a.start(); b.start()
    try:
        a.create("mm", 25, 4800)
        state_where(qb, b, lambda t: 25 in t and t[25][0] is None)
        a.kill("mm", 25, 4800)
        room = state_where(qb, b, lambda t: t.get(25, (None,))[0] is not None)
        killed = timers_from_room(room)["mm"][25][0]
        # server-time kill: "now" on B (its clock + offset) agrees within a second or two
        assert abs(b.now() - killed) < 2
        # B moves it to ch 26, A sees it
        b.move("mm", 25, 26, killed, 4800)
        state_where(qa, a, lambda t: 26 in t and 25 not in t and t[26][0] == pytest.approx(killed, abs=0.01))
        b.delete("mm", 26)
        state_where(qa, a, lambda t: t == {})
    finally:
        a.stop(); b.stop()


def test_simultaneous_kills_first_one_wins(server):
    qa, qb = queue.Queue(), queue.Queue()
    a = Session.host(server.url, qa.put)
    b = Session.join(server.url, a.code, qb.put)
    a.start(); b.start()
    try:
        a.create("mm", 10, 4800)
        state_where(qb, b, lambda t: 10 in t)
        a.kill("mm", 10, 4800)
        b.kill("mm", 10, 4800)          # same moment: whichever lands second is inside the cooldown
        end = time.time() + 5
        while server.rejected < 1 and time.time() < end:
            time.sleep(0.05)
        time.sleep(0.3)
        # Normally the later write is refused. If both land in the same millisecond they carry the
        # identical server timestamp, which the rules accept as a no-op: still only one kill.
        assert server.rejected in (0, 1) and server.tree["rooms"][a.code]["timers"]["mm-ch10"]["killed_at"]
        losers = []
        for q in (qa, qb):
            while not q.empty():
                m = q.get()
                if m[0] == "rejected":
                    losers.append(m[2:])
        assert losers == [("kill", ("mm", 10))] * server.rejected    # the refused player is told "just reset"
    finally:
        a.stop(); b.stop()


def test_join_errors(server):
    with pytest.raises(SyncError, match="NO SESSION"):
        Session.join(server.url, "ABCDEF", lambda m: None)
    with pytest.raises(SyncError, match="CAN'T REACH"):
        Session.join("http://127.0.0.1:9", "ABCDEF", lambda m: None)


def test_expired_session(server):
    a = Session.host(server.url, lambda m: None)
    server.tree["rooms"][a.code]["updated"] -= (sync.EXPIRE_SEC + 3600) * 1000
    before = server.tree["rooms"][a.code]["updated"]
    with pytest.raises(SyncError, match="EXPIRED"):
        Session.join(server.url, a.code, lambda m: None)
    assert server.tree["rooms"][a.code]["updated"] == before     # not revived


def test_end_for_everyone(server):
    qa, qb = queue.Queue(), queue.Queue()
    a = Session.host(server.url, qa.put)
    b = Session.join(server.url, a.code, qb.put)
    a.start(); b.start()
    try:
        wait_for(qb, lambda m: m[0] == "state" and m[2])
        a.end_for_everyone()
        wait_for(qb, lambda m: m[0] == "state" and m[2] is None)
    finally:
        a.stop(); b.stop()


def test_adopt_update_shifts_to_server_clock():
    upd = sync.adopt_update([("mm", 25, 1000.0, 4800), ("sh", 3, None, 3600), ("st", 7, 5100.0, 10)],
                            offset=-90, server_now=4950.0)
    assert upd["timers/mm-ch25"] == {"channel": 25, "duration": 4800, "killed_at": 910000}
    assert upd["timers/sh-ch3"] == {"channel": 3, "duration": 3600}
    # kill "in the future" for the server (PC clock ahead) is pulled back to just before now
    assert upd["timers/st-ch7"] == {"channel": 7, "duration": 60, "killed_at": 4949000}


def test_host_can_bring_their_timers(server):
    q = queue.Queue()
    now = time.time()
    mine = [("mm", 12, now - 600, 4800), ("mm", 3, now - 4900, 4800), ("mm", 40, None, 4800)]
    a = Session.host(server.url, q.put, timers=mine)
    a.start()
    try:
        room = state_where(q, a, lambda t: len(t) == 3)
        t = timers_from_room(room)["mm"]
        # same time left as on the host's own list, despite the server clock being 90 s ahead
        assert abs((t[12][0] + t[12][1] - a.now()) - (4800 - 600)) < 2
        assert abs((t[3][0] + t[3][1] - a.now()) - (4800 - 4900)) < 2     # overdue stays overdue
        assert t[40][0] is None
        assert server.rejected == 0
    finally:
        a.stop()


def test_group_reset_and_clear_all(server):
    qa, qb = queue.Queue(), queue.Queue()
    a = Session.host(server.url, qa.put, timers=[("mm", 5, time.time() - 60, 4800), ("mm", 9, time.time() - 30, 4800)])
    b = Session.join(server.url, a.code, qb.put)
    a.start(); b.start()
    try:
        state_where(qb, b, lambda t: len(t) == 2 and all(v[0] for v in t.values()))
        a.reset_all("mm", [5, 9])
        state_where(qb, b, lambda t: sorted(t) == [5, 9] and all(v[0] is None for v in t.values()))
        a.clear_all("mm", [5, 9])
        state_where(qb, b, lambda t: t == {})
        assert server.rejected == 0
        assert server.tree["rooms"][a.code]["created"]       # the room itself is still there
    finally:
        a.stop(); b.stop()


def test_room_keys_per_boss_and_old_keys_ignored():
    room = {"timers": {"mm-ch25": {"channel": 25, "duration": 4800, "killed_at": 1000},
                       "sh-ch25": {"channel": 25, "duration": 3600},
                       "ch7": {"channel": 7, "duration": 4800},              # v1.4 format: ignored
                       "zz-ch1": {"channel": 1, "duration": 60},             # unknown boss
                       "st-ch9": {"channel": 8, "duration": 60}}}            # key/channel mismatch
    t = timers_from_room(room)
    assert t["mm"] == {25: (1.0, 4800.0)} and t["sh"] == {25: (None, 3600.0)}
    assert t["st"] == {} and t["zm"] == {} and t["rm"] == {}


def test_bosses_are_independent_in_a_group(server):
    qa, qb = queue.Queue(), queue.Queue()
    a = Session.host(server.url, qa.put, timers=[("mm", 25, time.time() - 60, 4800)])
    b = Session.join(server.url, a.code, qb.put)
    a.start(); b.start()
    try:
        b.create("sh", 25, 3600)             # same channel, different boss
        b.kill("sh", 25, 3600)
        room = state_where(qa, a, lambda t: t.get(25, (None,))[0] is not None, boss="sh")
        t = timers_from_room(room)
        assert 25 in t["mm"] and 25 in t["sh"] and t["mm"][25][0] != t["sh"][25][0]
        a.clear_all("sh", [25])               # clearing Shade leaves Mushmom alone
        room = state_where(qb, b, lambda t: t == {}, boss="sh")
        assert 25 in timers_from_room(room)["mm"]
        assert server.rejected == 0
    finally:
        a.stop(); b.stop()


def test_transfer_between_bosses_in_a_group(server):
    qa, qb = queue.Queue(), queue.Queue()
    now = time.time()
    a = Session.host(server.url, qa.put, timers=[("mm", 4, now - 300, 4800), ("mm", 9, None, 4800)])
    b = Session.join(server.url, a.code, qb.put)
    a.start(); b.start()
    try:
        room = state_where(qb, b, lambda t: len(t) == 2)
        k4 = timers_from_room(room)["mm"][4][0]
        a.transfer("mm", "sh", [(4, k4, 4800), (9, None, 4800)])
        room = state_where(qb, b, lambda t: sorted(t) == [4, 9], boss="sh")
        t = timers_from_room(room)
        assert t["mm"] == {} and t["sh"][4][0] == pytest.approx(k4, abs=0.01) and t["sh"][9][0] is None
        assert server.rejected == 0
    finally:
        a.stop(); b.stop()


# ------------------------------------------------------------- share codes
def test_share_code_hands_over_a_copy_and_tells_the_host(server):
    q, now = queue.Queue(), time.time()
    s = sync.Share.open(server.url, q.put, [("mm", 12, now - 600, 4800), ("sh", 3, None, 3600)])
    s.start()
    try:
        first = wait_for(q, lambda m: m[0] == "state" and m[2])[2]
        got = sync.fetch_timers(server.url, s.code)
        assert [(b, ch, d) for b, ch, _k, d in got] == [("mm", 12, 4800), ("sh", 3, 3600)]
        assert abs(got[0][2] - (now - 600)) < 1.5 and got[1][2] is None       # my clock, not the server's
        time.sleep(0.3)
        assert q.empty()                       # looking doesn't count as taking
        sync.confirm_share(server.url, s.code)
        assert wait_for(q, lambda m: m[0] == "state")[2]["updated"] != first["updated"]
        assert server.rejected == 0
    finally:
        s.close()


def test_share_follows_the_hosts_list_without_a_false_receipt(server):
    q, now = queue.Queue(), time.time()
    s = sync.Share.open(server.url, q.put, [("mm", 1, now - 600, 4800), ("mm", 2, now - 600, 4800)])
    s.start()
    try:
        first = wait_for(q, lambda m: m[0] == "state" and m[2])[2]
        s.change([("mm", 1)], [("mm", 2, now - 5, 4800), ("sh", 9, now - 50, 4800)])
        room = wait_for(q, lambda m: m[0] == "state" and "sh-ch9" in m[2].get("timers", {}))[2]
        assert room["updated"] == first["updated"] and server.rejected == 0
        got = {(b, ch): k for b, ch, k, _d in sync.fetch_timers(server.url, s.code)}
        assert set(got) == {("mm", 2), ("sh", 9)} and abs(got[("mm", 2)] - (now - 5)) < 1.5
        # an emptied list is still an open code
        s.change([("mm", 2), ("sh", 9)], [])
        wait_for(q, lambda m: m[0] == "state" and "timers" not in m[2])
        assert sync.fetch_timers(server.url, s.code) == []
    finally:
        s.close()


def test_share_code_is_not_a_group_and_closing_it_is_final(server):
    s = sync.Share.open(server.url, lambda m: None, [("mm", 1, None, 4800)])
    with pytest.raises(SyncError, match="USE IMPORT"):
        Session.join(server.url, s.code, lambda m: None)
    s.close()
    end = time.time() + 5
    while server.tree and server.tree["rooms"].get(s.code) and time.time() < end:
        time.sleep(0.02)
    sync.confirm_share(server.url, s.code)          # a late receipt doesn't bring the room back
    with pytest.raises(SyncError, match="NO TIMERS"):
        sync.fetch_timers(server.url, s.code)


def test_import_from_a_group_code_leaves_the_group_alone(server):
    a = Session.host(server.url, lambda m: None, timers=[("mm", 5, time.time() - 60, 4800)])
    before = server.tree["rooms"][a.code]["updated"]
    assert len(sync.fetch_timers(server.url, a.code)) == 1
    sync.confirm_share(server.url, a.code)
    assert server.tree["rooms"][a.code]["updated"] == before
    server.tree["rooms"][a.code]["updated"] -= (sync.EXPIRE_SEC + 3600) * 1000
    with pytest.raises(SyncError, match="EXPIRED"):
        sync.fetch_timers(server.url, a.code)


def test_adding_earlier_kills_to_a_group(server):
    qa, now = queue.Queue(), time.time()
    a = Session.host(server.url, qa.put, timers=[("mm", 5, now - 60, 4800)])
    a.start()
    try:
        state_where(qa, a, lambda t: 5 in t)
        a.put_timers([("mm", 5, now - 1000, 4800), ("mm", 6, now - 2000, 4800)])    # one replaces, one is new
        room = state_where(qa, a, lambda t: 6 in t and 5 in t)
        t = timers_from_room(room)["mm"]
        assert abs(t[5][0] - a.offset - (now - 1000)) < 1 and abs(t[6][0] - a.offset - (now - 2000)) < 1
        assert server.rejected == 0
    finally:
        a.stop()
