from phosphor import bosses


def test_every_boss_has_a_full_size_icon():
    assert len(set(bosses.IDS)) == len(bosses.IDS) == 6
    for b in bosses.IDS:
        rows = bosses.ICONS[b]
        assert len(rows) == bosses.H and all(len(r) == bosses.W for r in rows), b
        assert set("".join(rows)) <= set(".#ockw"), b
        assert "#" in "".join(rows), b                  # something has to follow hover / cooldown
        assert len(bosses.SHORT[b]) <= 9


def _outline(boss):
    return ["".join("." if ch == "." else "x" for ch in row) for row in bosses.ICONS[boss]]


def test_icons_can_be_told_apart_without_colour():
    for i, a in enumerate(bosses.IDS):
        for b in bosses.IDS[i + 1:]:
            diff = sum(x != y for ra, rb in zip(_outline(a), _outline(b)) for x, y in zip(ra, rb))
            assert diff >= 10, (a, b, diff)


def test_accent_colours_are_all_different_and_used():
    assert len(set(bosses.ACCENTS.values())) == len(bosses.ACCENTS)
    for b in bosses.IDS:
        assert (b in bosses.ACCENTS) == bool(set("ckw") & set("".join(bosses.ICONS[b]))), b


def test_king_clang_names():
    assert bosses.NAMES["kc"] == "King Clang" and bosses.SHORT["kc"] == "K.CLANG"
