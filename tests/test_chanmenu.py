"""Finding the game's channel menu. The pictures are drawn here: same sizes and colours, no game art."""
import pytest

from phosphor import chanmenu
from phosphor.chanmenu import Menu, Picture, Watcher, find

GREY, OUTLINE, PAPER, BANNER = (177, 177, 177), (156, 156, 156), (245, 246, 247), (74, 131, 188)
BLUE, WHITE, SCENE = (54, 170, 221), (255, 255, 255), (30, 25, 45)


class Screen:
    def __init__(self, w, h, color=SCENE):
        self.w, self.h = w, h
        self.px = bytearray(self._c(color) * (w * h))

    @staticmethod
    def _c(rgb):
        return bytes((rgb[2], rgb[1], rgb[0], 0))

    def box(self, x0, y0, x1, y1, color):
        x0, x1 = max(0, round(x0)), min(self.w, round(x1))
        for y in range(max(0, round(y0)), min(self.h, round(y1))):
            i = y * self.w * 4
            self.px[i + x0 * 4:i + x1 * 4] = self._c(color) * max(0, x1 - x0)

    def picture(self, x=0, y=0, w=None, h=None):
        w, h = w or self.w, h or self.h
        rows = []
        for yy in range(y, y + h):
            i = (yy * self.w + x) * 4
            rows.append(bytes(self.px[i:i + w * 4]))
        return Picture(b"".join(rows), w, h)


def draw(screen, x, y, s, channels=40, colors=None):
    """The menu with its first button's grey starting at (x, y), s screen pixels per game pixel."""
    rows = -(-channels // 8)
    screen.box(x - 5 * s, y - 50 * s, x + 562 * s, y + (rows * 22 + 40) * s, PAPER)
    screen.box(x - 2 * s, y - 42 * s, x + 558 * s, y - 13 * s, BANNER)
    for n in range(channels):
        bx, by = x + n % 8 * 70 * s, y + n // 8 * 22 * s
        screen.box(bx - s, by - s, bx + 67 * s, by + 19 * s, OUTLINE)
        screen.box(bx, by, bx + 66 * s, by + 18 * s, (colors or {}).get(n + 1, GREY))
        for i in range(4):                                  # "CH.n"
            screen.box(bx + (9 + i * 7) * s, by + 5 * s, bx + (13 + i * 7) * s, by + 13 * s, WHITE)


def close(menu, x, y, s, channels=40):
    return (menu is not None and menu.channels == channels and abs(menu.scale - s) < 0.03
            and abs(menu.x - x) <= max(2, s) and abs(menu.y - y) <= max(2, s))


@pytest.mark.parametrize("s", [0.667, 1, 1.25, 1.333, 1.5, 2, 3])
def test_found_at_any_size(s):
    scr = Screen(round(760 * s), round(260 * s))
    draw(scr, 60 * s, 80 * s, s)
    assert close(find(scr.picture()), 60 * s, 80 * s, s)


@pytest.mark.parametrize("colors", [{29: BLUE}, {1: BLUE}, {8: BLUE, 7: (210, 210, 210)}, {33: BLUE, 40: WHITE}])
def test_the_channel_youre_on_can_be_anywhere(colors):
    scr = Screen(760, 260)
    draw(scr, 60, 80, 1, colors=colors)
    assert close(find(scr.picture()), 60, 80, 1)


@pytest.mark.parametrize("channels", [20, 24, 30, 48])
def test_worlds_with_more_or_fewer_channels(channels):
    scr = Screen(760, 300)
    draw(scr, 60, 80, 1, channels)
    assert close(find(scr.picture()), 60, 80, 1, channels)


def test_other_things_are_not_the_menu():
    assert find(Screen(800, 300).picture()) is None
    assert find(Screen(800, 300, GREY).picture()) is None
    scr = Screen(760, 260)
    draw(scr, 60, 80, 1)
    scr.box(0, 0, 760, 74, SCENE)                           # same buttons, no blue banner
    assert find(scr.picture()) is None
    scr = Screen(760, 260)
    draw(scr, 60, 80, 1)
    scr.box(60 + 3 * 70 - 3, 60, 760, 260, SCENE)           # only three across
    assert find(scr.picture()) is None


def test_borders_go_around_the_button_and_dont_hide_the_menu():
    scr = Screen(1500, 520)
    draw(scr, 100, 160, 2)
    menu = find(scr.picture())
    assert menu.button(1) == (100, 160, 232, 196) and menu.button(10) == (240, 204, 372, 240)
    assert menu.button(0) is None and menu.button(41) is None
    b = menu.border
    for ch in range(1, 41):                                 # every channel due at once
        l, t, r, d = menu.button(ch)
        for box in ((l - b, t - b, r + b, t), (l - b, d, r + b, d + b), (l - b, t, l, d), (r, t, r + b, d)):
            scr.box(*box, (0, 200, 43))
    assert find(scr.picture()) == menu


class Eyes:
    def __init__(self, screen):
        self.screen, self.front, self.sizes = screen, True, []

    def game(self):
        return (0, 0, self.screen.w, self.screen.h) if self.front else None

    def grab(self, x, y, w, h):
        self.sizes.append(w * h)
        x, y = max(0, x), max(0, y)
        return self.screen.picture(x, y, min(w, self.screen.w - x), min(h, self.screen.h - y))


def test_watcher_reports_open_move_and_close():
    scr = Screen(1000, 600)
    w = Watcher(Eyes(scr))
    w.look()
    assert w.out.empty()
    draw(scr, 200, 200, 1)
    w.look()
    assert close(w.out.get_nowait(), 200, 200, 1)
    w.look()
    assert w.out.empty() and w.eyes.sizes[-1] < 1000 * 600 / 2      # still there: only looks at that part
    scr.box(0, 0, 1000, 600, SCENE)
    draw(scr, 300, 260, 1)
    w.look()
    assert close(w.out.get_nowait(), 300, 260, 1)
    scr.box(0, 0, 1000, 600, SCENE)
    w.look()
    assert w.out.get_nowait() is None
    w.eyes.front, n = False, len(w.eyes.sizes)
    w.look()
    assert len(w.eyes.sizes) == n                                    # another window in front: no pictures


def test_off_unless_turned_on():
    from phosphor.config import DEFAULTS
    assert DEFAULTS["mark_channels"] is False


def test_bounds_hold_every_border():
    m = Menu(100, 50, 2, 40)
    x0, y0, x1, y1 = m.bounds()
    for ch in (1, 8, 33, 40):
        l, t, r, d = m.button(ch)
        assert x0 <= l - m.border and y0 <= t - m.border and x1 >= r + m.border and y1 >= d + m.border
    assert chanmenu.Menu(0, 0, 1, 20).rows == 3
