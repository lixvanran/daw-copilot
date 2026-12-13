"""Original demo arrangements built only from bundled LMMS instruments."""

from lmms_project import BAR_TICKS

STYLES = {"pulse": "夜行脉冲 / Night Pulse", "rock": "慢燃 / Slow Burn"}


def _pulse():
    """8-bar electronic sketch: half-time verse, four-on-floor lift."""
    kick, bass, pad, lead = [], [], [], []
    chords = (
        (45, (57, 60, 64), (69, 72, 76, 74), (76, 79, 81, 79)),  # Am
        (41, (53, 57, 60), (69, 72, 77, 76), (77, 81, 84, 81)),  # F
        (48, (55, 60, 64), (67, 72, 76, 72), (79, 76, 84, 79)),  # C
        (43, (55, 59, 62), (67, 71, 74, 71), (74, 79, 83, 79)),  # G
    )

    def add(track, bar, offset, duration, midi, velocity):
        track.append(dict(tick=bar * BAR_TICKS + offset, duration=duration, midi=midi, velocity=velocity))

    for bar in range(8):
        root, voicing, theme, hook = chords[bar % 4]
        lift = bar >= 4
        for pulse in ((0, 48, 96, 144) if lift else (0, 96)):
            add(kick, bar, pulse, 24, 36, 108 if pulse % 96 == 0 else 89)
        for offset, duration, pitch, velocity in (
            (0, 39, root, 105), (48, 31, root, 90), (96, 35, root + 12, 99), (144, 30, root, 90),
        ):
            add(bass, bar, offset, duration, pitch, velocity)
        for i, pitch in enumerate(voicing):
            add(pad, bar, i * 3, 180 - i * 3, pitch, 59 + i * 4)
        if lift:
            for offset, duration, pitch, velocity in zip((0, 36, 84, 120), (30, 30, 24, 49), hook, (108, 93, 104, 91)):
                add(lead, bar, offset, duration, pitch, velocity)
            if bar == 7:
                add(lead, bar, 168, 23, 81, 104)
        else:
            for offset, duration, pitch, velocity in zip((12, 48, 96, 144), (24, 34, 32, 33), theme, (92, 83, 95, 78)):
                add(lead, bar, offset, duration, pitch, velocity)
    return {"title": STYLES["pulse"], "bpm": 128, "bars": 8, "master_volume": 64, "tracks": [
        dict(name="底鼓 · Kick", instrument="kick", volume=43, pan=0, notes=kick),
        dict(name="贝斯 · Bass", instrument="bass", volume=36, pan=0, notes=bass),
        dict(name="铺底 · Chords", instrument="pad", volume=28, pan=-15, notes=pad),
        dict(name="主旋律 · Lead", instrument="lead", volume=32, pan=12, notes=lead),
    ]}


def _rock():
    """16-bar sketch: sparse first four bars, verse motif, then a denser chorus."""
    kick, bass, pad, lead = [], [], [], []
    # E minor: Em - C - G - D, one bar each.
    roots = (40, 36, 43, 38)
    voicings = ((55, 59, 64), (55, 60, 64), (55, 59, 62), (57, 62, 66))
    motif = (76, 79, 83, 81)
    chorus = (79, 83, 81, 84)

    def add(track, bar, offset, duration, midi, velocity):
        track.append(dict(tick=bar * BAR_TICKS + offset, duration=duration, midi=midi, velocity=velocity))

    for bar in range(16):
        root, voicing = roots[bar % 4], voicings[bar % 4]
        chorus_bar = bar >= 8
        for pulse in ((0, 48, 96, 144) if chorus_bar else (0, 96)):
            add(kick, bar, pulse, 18, 36, 106 if pulse == 0 else 88)
        if chorus_bar:
            for offset, duration, pitch, velocity in ((0, 45, root, 104), (48, 45, root + 7, 92),
                                                       (96, 45, root, 100), (144, 42, root + 12, 94)):
                add(bass, bar, offset, duration, pitch, velocity)
        else:
            for offset, duration, pitch, velocity in ((0, 90, root, 98), (96, 90, root, 92)):
                add(bass, bar, offset, duration, pitch, velocity)
        for i, pitch in enumerate(voicing):
            add(pad, bar, i * 3, 180 - i * 3, pitch, (68 if chorus_bar else 56) + i * 4)
        if chorus_bar:
            for offset, duration, pitch, velocity in zip((0, 36, 84, 120), (30, 30, 24, 60), chorus, (104, 96, 106, 94)):
                add(lead, bar, offset, duration, pitch, velocity)
            if bar == 15:
                add(lead, bar, 168, 23, 81, 100)
        elif bar >= 4:
            for offset, duration, pitch, velocity in zip((0, 48, 96, 144), (36, 36, 24, 42), motif, (94, 86, 98, 88)):
                add(lead, bar, offset, duration, pitch, velocity)
    return {"title": STYLES["rock"], "bpm": 96, "bars": 16, "master_volume": 62, "tracks": [
        dict(name="底鼓 · Kick", instrument="kick", volume=42, pan=0, notes=kick),
        dict(name="贝斯 · Bass", instrument="bass", volume=37, pan=0, notes=bass),
        dict(name="铺底 · Chords", instrument="pad", volume=29, pan=-18, notes=pad),
        dict(name="主旋律 · Lead", instrument="lead", volume=31, pan=14, notes=lead),
    ]}


def arrangement(style="pulse"):
    if style == "pulse":
        return _pulse()
    if style == "rock":
        return _rock()
    raise ValueError(f"unknown demo style: {style}")
