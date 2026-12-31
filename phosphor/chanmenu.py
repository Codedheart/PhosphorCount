"""Finds the game's CHANGE CHANNEL menu in a picture of its window. No Tk, no Windows calls.

The menu is a grid of 8 grey buttons per row. In the game's own pixels a button is 68 x 20, there is
one every 70 across and 22 down, and its middle is one flat grey. The game draws that at any size
(twice as big on a 4K screen), so the size is measured from the gap between buttons, not assumed.

Pictures are BGRX bytes, top row first, as Windows hands them over.
"""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass

COLS = 8
PITCH_X, PITCH_Y = 70, 22           # button to button, in the game's own pixels
FILL_W, FILL_H = 66, 18             # the flat grey part of a button
EDGE, GAP = 1, 2                    # its outline, and the space before the next one
PAPER = (245, 246, 247)             # the menu behind the buttons
MIN_SCALE, MAX_SCALE = 0.6, 5.0

# 1 for a channel value that can be the button grey (177, give or take), 0 for anything else
_GREY = bytes(1 if 169 <= v <= 185 else 0 for v in range(256))
_RUN = b"\1\1\1\0" * 10             # 10 grey pixels: the end of a button, right of its text


@dataclass(frozen=True)
class Menu:
    """Where the buttons are, in the picture's pixels."""
    x: float                        # left edge of channel 1's grey
    y: float                        # and its top
    scale: float                    # screen pixels per game pixel
    channels: int                   # how many buttons there are

    def button(self, channel: int) -> tuple[int, int, int, int] | None:
        """(left, top, right, bottom) of a button's grey middle."""
        if not 1 <= channel <= self.channels:
            return None
        row, col = divmod(channel - 1, COLS)
        x, y = self.x + col * PITCH_X * self.scale, self.y + row * PITCH_Y * self.scale
        return round(x), round(y), round(x + FILL_W * self.scale), round(y + FILL_H * self.scale)

    @property
    def rows(self) -> int:
        return -(-self.channels // COLS)

    def bounds(self) -> tuple[int, int, int, int]:
        """The whole grid, with the space a border needs around it."""
        m = self.border
        x0, y0, _r, _b = self.button(1)
        x1 = round(self.x + ((COLS - 1) * PITCH_X + FILL_W) * self.scale)
        y1 = round(self.y + ((self.rows - 1) * PITCH_Y + FILL_H) * self.scale)
        return x0 - m, y0 - m, x1 + m, y1 + m

    @property
    def border(self) -> int:
        """A border this thick covers a button's outline and the gap, never the grey itself,
        so the menu can still be recognised with borders on it."""
        return max(2, round((EDGE + GAP) * self.scale))

    def moved(self, dx: int, dy: int) -> "Menu":
        return Menu(self.x + dx, self.y + dy, self.scale, self.channels)


class Picture:
    def __init__(self, data, width: int, height: int) -> None:
        self.data, self.w, self.h = memoryview(data), width, height

    def row(self, y: int) -> bytes:
        i = y * self.w * 4
        return bytes(self.data[i:i + self.w * 4])

    def at(self, x: float, y: float) -> tuple[int, int, int] | None:
        """(red, green, blue), or None outside the picture."""
        x, y = int(x), int(y)
        if not (0 <= x < self.w and 0 <= y < self.h):
            return None
        i = (y * self.w + x) * 4
        b, g, r = self.data[i:i + 3]
        return r, g, b

    def grey(self, x: float, y: float) -> bool:
        p = self.at(x, y)
        return p is not None and all(_GREY[v] for v in p)


def _ends(row: bytes) -> list[int]:
    """x just past each run of button grey. Quick: the searching happens in C."""
    t, out, i = row.translate(_GREY), [], 0
    while True:
        i = t.find(_RUN, i)
        if i < 0 or len(out) > 200:
            return out
        while t.startswith(_RUN, i):                 # skip along the run
            i += len(_RUN)
        while t[i:i + 3] == b"\1\1\1":
            i += 4
        out.append(i // 4)


def _columns(ends: list[int]) -> list[tuple[float, list[int]]]:
    """Every (spacing, positions) that could be a row of 8 button ends, likeliest first. At least 5
    must be there: the channel you're on (blue) and the one under the mouse can be missing. The grey
    left of the text is just as evenly spaced, so there can be more than one; _grid tells them apart."""
    near = {}
    for e in ends:
        for d in (0, -1, 1, -2, 2):
            near.setdefault(e + d, e)
    found = []
    for i, a in enumerate(ends):
        for b in ends[i + 1:]:
            p = b - a
            if p < PITCH_X * MIN_SCALE:
                continue
            if p > PITCH_X * MAX_SCALE:
                break
            hits = [(k, near[a + k * p]) for k in range(COLS) if a + k * p in near]
            if len(hits) >= 5:
                (k0, e0), (k1, e1) = hits[0], hits[-1]
                found.append(((e1 - e0) / (k1 - k0), [e for _k, e in hits]))
    found.sort(key=lambda f: -len(f[1]))
    out, seen = [], set()
    for pitch, hits in found:
        if hits[0] not in seen:
            seen.update(hits)
            out.append((pitch, hits))
    return out[:6]


def _grid(pic: Picture, y: int, pitch: float, ends: list[int]) -> Menu | None:
    """Work out the whole menu from one row of button ends, or None if it isn't the menu."""
    s = pitch / PITCH_X
    first = ends[0]
    inset = 5 * s                                    # inside the button's end, clear of its text
    # the row we hit may lack its first or last button, so look for more on both sides
    cols = [first + k * pitch for k in range(-(COLS - 1), COLS)]
    reach = int(14 * PITCH_Y * s)
    top, bottom = max(0, y - reach), min(pic.h, y + reach)
    grey = [[pic.grey(x - inset, yy) for yy in range(top, bottom)] for x in cols]

    def runs(col):
        out, start = [], None
        for i, on in enumerate(col + [False]):
            if on and start is None:
                start = i
            elif not on and start is not None:
                if abs(i - start - FILL_H * s) <= max(3, s * 2):
                    out.append(top + start)
                start = None
        return out
    tops = [runs(c) for c in grey]
    # a real column has buttons at the same heights as its neighbours, one every 22
    here = [min((t for t in ts if t <= y < t + FILL_H * s + 2), default=None) for ts in tops]
    known = [t for t in here if t is not None]
    if len(known) < 5:
        return None
    base = sorted(known)[len(known) // 2]
    tol = max(2.5, s * 1.2)
    # above the text a button is one unbroken grey bar, 66 wide
    bar = base + 2.5 * s
    whole = sum(all(pic.grey(x - d * s, bar) for d in range(2, FILL_W - 1, 2)) for x in cols)
    if whole < 5:
        return None

    def button(k: int, row: int) -> bool:
        want = base + row * PITCH_Y * s
        return any(abs(t - want) <= tol for t in tops[k])
    rows = [0]
    while sum(button(k, rows[0] - 1) for k in range(len(cols))) >= 4:
        rows.insert(0, rows[0] - 1)
    while sum(button(k, rows[-1] + 1) for k in range(len(cols))) >= 1:
        rows.append(rows[-1] + 1)
    used = [k for k in range(len(cols)) if any(button(k, r) for r in rows)]
    if not used or used[-1] - used[0] != COLS - 1:
        return None                                  # not exactly 8 across
    # measure again halfway down a button: its corners are cut, so near the top it ends sooner
    middle = _ends(pic.row(min(pic.h - 1, int(base + FILL_H * s / 2))))
    exact = [(k, e) for k in used for e in middle if abs(e - cols[k]) <= 2 * s]
    slip = sorted(e - cols[k] for k, e in exact)[len(exact) // 2] if exact else 0
    x0 = cols[used[0]] + slip - FILL_W * s
    y0 = base + rows[0] * PITCH_Y * s
    # the world's name sits on a blue banner right above
    blue = 0
    for k in range(used[0], used[0] + COLS):
        p = pic.at(cols[k] - inset, y0 - 19 * s)
        blue += p is not None and p[2] > p[0] + 60 and p[2] > p[1] + 25
    if blue < 5:
        return None
    # the last row can be short
    count = (len(rows) - 1) * COLS
    last = base + rows[-1] * PITCH_Y * s + FILL_H * s / 2
    for k in range(COLS):
        p = pic.at(cols[used[0] + k] - inset, last)
        if p is None or max(abs(a - b) for a, b in zip(p, PAPER)) <= 6:
            break
        count += 1
    return Menu(x0, y0, s, count)


def find(pic: Picture) -> Menu | None:
    """The channel menu in this picture, or None if it isn't open."""
    tried = set()
    for y in range(4, pic.h, 8):                     # a button is at least 11 high, so none is missed
        ends = _ends(pic.row(y))
        if len(ends) < 5:
            continue
        for pitch, at in _columns(ends):
            spot = (round(pitch), at[0] // 4, y // 24)
            if spot in tried:
                continue
            tried.add(spot)
            menu = _grid(pic, y, pitch, at)
            if menu:
                return menu
    return None


class Watcher:
    """Looks for the menu on its own thread, only while asked to and only while the game is in front.

    ``eyes`` does the looking (winapi on Windows, a stand-in in tests):
        eyes.game() -> (left, top, width, height) of the game's window if it's in front, else None
        eyes.grab(left, top, width, height) -> Picture or None
    Results go on ``out`` as a Menu in screen pixels, or None once it's gone.
    """

    SEARCH_SEC = 0.35               # how often to look for it
    FOLLOW_SEC = 0.10               # while it's open: notice quickly when it closes or moves

    def __init__(self, eyes) -> None:
        self.eyes = eyes
        self.out: "queue.Queue[Menu | None]" = queue.Queue()
        self.menu: Menu | None = None
        self._want = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def want(self, on: bool) -> None:
        if on:
            self._want.set()
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True, name="channel-menu")
                self._thread.start()
        else:
            self._want.clear()

    def stop(self) -> None:
        self._stop.set()
        self._want.set()

    def look(self) -> None:
        """One look. While the menu is open only the area around it is checked."""
        found = None
        if self.menu:
            x0, y0, x1, y1 = self.menu.bounds()
            up = round(24 * self.menu.scale)          # as far as the blue banner
            found = self._find(x0 - 8, y0 - up, x1 - x0 + 16, y1 - y0 + up + 8)
        if found is None:
            game = self.eyes.game()
            if game:
                found = self._find(*game)
        if found != self.menu:
            self.menu = found
            self.out.put(found)

    def _find(self, x: int, y: int, w: int, h: int) -> Menu | None:
        pic = self.eyes.grab(x, y, w, h)
        menu = find(pic) if pic else None
        return menu.moved(x, y) if menu else None

    def _run(self) -> None:
        while not self._stop.is_set():
            if not self._want.is_set():
                if self.menu:
                    self.menu = None
                    self.out.put(None)
                self._want.wait()
                continue
            try:
                self.look()
            except Exception:                         # e.g. the screen was locked: try again later
                self._stop.wait(2.0)
            self._stop.wait(self.FOLLOW_SEC if self.menu else self.SEARCH_SEC)
