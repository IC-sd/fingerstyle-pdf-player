"""Printed rhythm reader adapted from F100Pilot/PDF-to-GP5 (MIT).
Copyright (c) 2026 F100Pilot. Revision 260f8a407865d7baea9814278d42e9220625ef5b.
Source: app/rhythm.py, app/extract/{raster_tab,rhythm_marks,pdf_reader}.py and app/model.py.
Local adaptation: accepts raster-clipped hanging stems at the staff edge and
ringed half-note stems beside hanging notes; standalone imports/data types;
input is already located TAB geometry.
Full license: backend/licenses/PDF-to-GP5-MIT.txt.
"""
from __future__ import annotations
from dataclasses import dataclass
from collections import Counter
from statistics import median
from types import SimpleNamespace as Page
import itertools
import cv2
import numpy as np

def _cv(): return cv2, np


def _rings(glyph, dark, groups, spacing: float, k: float) -> list['Char']:
    """PDF-to-GP5 raster_tab._rings: explicit rings around half-note chords.

    Kept separate from the rhythm-stem reader: the enclosed digits must remain
    available to pitch OCR, while the enclosing stroke is a duration symbol.
    """
    out = []
    upright = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(3, round(0.5 * spacing))))
    through = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, upright).astype(bool)
    for group in groups:
        top, bottom = round(group[0][0]), round(group[-1][0])
        y0 = max(0, top - round(spacing))
        y1 = min(glyph.shape[0], bottom + round(spacing) + 1)
        band = (glyph[y0:y1] | through[y0:y1]).astype(np.uint8)
        contours, hierarchy = cv2.findContours(band, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if hierarchy is None:
            continue
        for i, contour in enumerate(contours):
            parent = hierarchy[0][i][3]
            if parent < 0:
                continue
            hx, hy, hw, hh = cv2.boundingRect(contour)
            chord_ring = 0.5 * spacing <= hw <= 3 * spacing and hh >= 2.5 * spacing
            # A one-note oval is shorter than the upstream multi-note ring.
            # Its *hole* still spans more than a printed digit's full height
            # and width, so the holes inside 0/6/8/9 cannot qualify.
            single_ring = (0.8 * spacing <= hw <= 2.5 * spacing
                           and 1.25 * spacing <= hh < 2.5 * spacing
                           and 0.6 <= hw / hh <= 1.8)
            if not (chord_ring or single_ring):
                continue
            filled = np.zeros_like(band)
            cv2.drawContours(filled, contours, parent, 1, cv2.FILLED)
            reach = 2 * round(0.4 * spacing) + 1
            inner = cv2.erode(filled, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (reach, reach)))
            glyph[y0:y1][(filled & ~inner.astype(bool)).astype(bool)] = False
            out.append(Char(HALF_RING, (hx - 2) * k, (hx + hw + 2) * k, (y0 + hy) * k, (y0 + hy + hh) * k))
    return out


@dataclass(frozen=True)
class Char:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    font: str = ""  # font name without the subset prefix, e.g. "Edwin-Bold"

    @property
    def bold(self) -> bool:
        return "bold" in self.font.lower()

    @property
    def italic(self) -> bool:
        name = self.font.lower()
        return "italic" in name or "oblique" in name

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def yc(self) -> float:
        return (self.top + self.bottom) / 2

@dataclass(frozen=True)
class Segment:
    x0: float
    x1: float
    top: float
    bottom: float
    rising: bool | None = None  # straight oblique stroke: True when it goes up left to right

    @property
    def is_horizontal(self) -> bool:
        return (self.bottom - self.top) <= 1.5 and (self.x1 - self.x0) > 3 * (self.bottom - self.top + 0.1)

    @property
    def is_vertical(self) -> bool:
        return (self.x1 - self.x0) <= 1.5 and (self.bottom - self.top) > 3 * (self.x1 - self.x0 + 0.1)

@dataclass(frozen=True)
class RhythmMark:
    """A printed rhythm symbol: a note stem (with beams/flags/dots) or a rest.

    ``units`` is the duration in 32nd notes, or None when the symbol was found
    but cannot be expressed (e.g. inside a tuplet other than a triplet).
    """

    x: float
    units: int | None
    tuplet: bool = False  # under a "3" (or "6") bracket: played in 2/3 of its written length
    is_rest: bool = False
    vibrato: bool = False

REST_UNITS = {"": 32, "": 16, "": 8, "": 4, "": 2, "": 1}

FLAG_UNITS = {"": 4, "": 4, "": 2, "": 2, "": 1, "": 1}

HALF_RING = "\ue0a3"

AUGMENTATION_DOT = ""

BEAM_UNITS = {1: 4, 2: 2, 3: 1}

_DOTTED = {1: None, 2: 3, 4: 6, 8: 12, 16: 24, 32: 48}

def glyph_ys(char: Char) -> tuple[float, float]:
    """Plausible vertical centres of a music-font glyph.

    Text extraction reports the font's full em box, and music fonts draw far
    above their baseline, so the box can sit about one em below the symbol.
    Both the box centre and the corrected position are tried.
    """
    size = char.bottom - char.top
    return char.yc, char.top - 0.9 * size

def _near(char: Char, y: float, tolerance: float) -> bool:
    return any(abs(candidate - y) <= tolerance for candidate in glyph_ys(char))

def _on_common_end(stem: Segment, stems: list[Segment], below: bool, spacing: float) -> bool:
    """The stem ends where most of ``stems`` do (to a quarter of a space)."""
    ends = Counter(round((s.bottom if below else s.top) / (0.25 * spacing)) for s in stems)
    common = ends.most_common(1)[0][0] * 0.25 * spacing
    return abs((stem.bottom if below else stem.top) - common) <= 0.3 * spacing

def _stems(page: Page, top: float, bottom: float, x0: float, x1: float, spacing: float) -> tuple[list[Segment], bool]:
    """Stems below the staff (or above it, if that side has more, or if those below are a
    neighbouring staff's), and whether they hang from their numbers.

    An editor prints every stem to one line (half notes' are shorter, starting further from the
    staff); requiring that common end keeps out unrelated ticks (e.g. the end of a "P.M." line).
    A tab book hangs each stem from the chord's lowest number, through the staff's last line: they
    end where they may.
    """

    def start(seg: Segment, below: bool) -> float:
        return seg.top - bottom if below else top - seg.bottom

    def candidates(below: bool) -> tuple[list[Segment], bool]:
        found = []
        for seg in page.segments:
            length = seg.bottom - seg.top
            if not seg.is_vertical or not (x0 < seg.x0 < x1) or not (0.5 * spacing <= length <= 4 * spacing):
                continue
            if 0 <= start(seg, below) <= 3 * spacing:
                found.append(seg)
        if not found:
            return [], False
        # a tab book's stems hang from the numbers through the staff's last line (an editor's start
        # 2/3 of a space under it); a chord whose lowest number is on that line hangs its stem from
        # under the number's box
        if sum(start(s, below) <= 0.25 * spacing for s in found) >= 0.3 * len(found):
            # A mixed tab-book line can contain both hanging eighth notes and
            # detached short half-note stems. The explicit closed ring is the
            # evidence for retaining the latter, not a missing meter balance.
            rings = [c for c in getattr(page, 'chars', ())
                     if c.text == HALF_RING and c.top <= bottom and c.bottom >= top]
            return [s for s in found if start(s, below) <= 0.75 * spacing or (
                _on_common_end(s, found, below, spacing)
                and any(c.x0 - 0.3 * spacing <= (s.x0 + s.x1) / 2 <= c.x1 + 0.3 * spacing for c in rings)
            )], True
        return [s for s in found if _on_common_end(s, found, below, spacing)], False

    (below, below_hang), (above, above_hang) = candidates(True), candidates(False)
    if below and above:
        # Staves printed close together: the stems hanging from the staff above can reach this
        # one, their ends two spaces or more away. A staff's own stems start within 2/3 of a
        # space of it (5/3 for a half note's).
        far_below = median(s.top - bottom for s in below) >= 2 * spacing
        far_above = median(top - s.bottom for s in above) >= 2 * spacing
        if far_below != far_above:
            return (above, above_hang) if far_below else (below, below_hang)
    return (below, below_hang) if len(below) >= len(above) else (above, above_hang)

def _beam_shapes(page: Page, spacing: float) -> list[Segment]:
    shapes = [*page.curves, *page.segments]
    return [
        s for s in shapes if 0.15 * spacing <= (s.bottom - s.top) <= 0.45 * spacing and (s.x1 - s.x0) >= 0.5 * spacing
    ]

TRIPLET_DIGITS = ("3", "6")

def _overlaps(char: Char, low: float, high: float) -> bool:
    return char.bottom >= low and char.top <= high

def _tuplet_span(page: Page, digit: Char, spacing: float) -> tuple[float, float] | None:
    """The x span of a triplet / sextuplet bracket: a "3" or "6" between two horizontal strokes
    (the bracket's arms); None for other numbers or an unbracketed digit."""
    if digit.text not in TRIPLET_DIGITS:
        return None
    arms = [s for s in page.segments if s.is_horizontal and abs((s.top + s.bottom) / 2 - digit.yc) <= 0.6 * spacing]
    left = [s for s in arms if digit.x0 - spacing <= s.x1 <= digit.x0 + 1 and s.x1 - s.x0 <= 8 * spacing]
    right = [s for s in arms if digit.x1 - 1 <= s.x0 <= digit.x1 + spacing and s.x1 - s.x0 <= 8 * spacing]
    if not left or not right:
        return None
    return min(s.x0 for s in left), max(s.x1 for s in right)

def _dot_candidates(page: Page, spacing: float) -> tuple[list[Char], list[Segment]]:
    """Dot glyphs and small filled shapes, filtered once per staff (not once per stem)."""
    glyphs = [c for c in page.chars if c.text == AUGMENTATION_DOT]
    shapes = [
        s
        for s in page.curves
        if 0.1 * spacing <= s.x1 - s.x0 <= 0.35 * spacing and 0.1 * spacing <= s.bottom - s.top <= 0.35 * spacing
    ]
    return glyphs, shapes

def _has_dot(x: float, low: float, high: float, dots: tuple[list[Char], list[Segment]], spacing: float) -> bool:
    """Augmentation dot just right of a stem or rest (glyph or small filled shape)."""
    glyphs, shapes = dots
    for char in glyphs:
        beside = x < char.x0 <= x + 1.5 * spacing
        if beside and any(low - spacing <= y <= high + spacing for y in glyph_ys(char)):
            return True
    for shape in shapes:
        beside = (
            x < shape.x0 <= x + 1.2 * spacing
            and low - 0.6 * spacing <= (shape.top + shape.bottom) / 2 <= high + 0.6 * spacing
        )
        if beside:
            return True
    return False

def _apply_dot(units: int | None, dotted: bool) -> int | None:
    if not dotted or units is None:
        return units
    return _DOTTED.get(units)

def read_rhythm(page: Page, top: float, bottom: float, x0: float, x1: float, spacing: float) -> list[RhythmMark]:
    """Rhythm marks for one tab staff, or [] when the staff has no stems."""
    stems, hanging = _stems(page, top, bottom, x0, x1, spacing)
    if not stems:
        return []
    below = stems[0].top > bottom
    # Half notes have shorter stems than the rest; a line of only half notes must not take them for
    # the norm (stems are about two staff spaces long).
    typical = max(median(s.bottom - s.top for s in stems), 1.5 * spacing)
    # A half note's shorter stem starts further from the staff and ends where the others do; in a
    # tab book every stem hangs from its note, ending where it may: a short one is still a quarter.
    usual_end = median(s.bottom if below else s.top for s in stems)
    beams = _beam_shapes(page, spacing)
    flag_chars = [c for c in page.chars if c.text in FLAG_UNITS]
    rings = [c for c in page.chars if c.text == HALF_RING and c.top <= bottom and c.bottom >= top]
    dots = _dot_candidates(page, spacing)
    zone_low = min(s.top for s in stems)
    zone_high = max(s.bottom for s in stems)
    # Tuplet numbers sit just beyond the beams. A bracketed "3" / "6" spans a triplet / sextuplet
    # (2/3 of the written lengths); any other digit there makes durations unreliable.
    tuplet_digits = [
        c
        for c in page.chars
        if c.text.isdigit()
        and x0 < c.xc < x1
        and (
            _overlaps(c, zone_high, zone_high + 1.2 * spacing)
            if below
            else _overlaps(c, zone_low - 1.2 * spacing, zone_low)
        )
    ]
    spans = [span for c in tuplet_digits if (span := _tuplet_span(page, c, spacing)) is not None]
    tuplet_xs = [c.xc for c in tuplet_digits if _tuplet_span(page, c, spacing) is None]

    def in_triplet(x: float) -> bool:
        return any(a - 0.3 * spacing <= x <= b + 0.3 * spacing for a, b in spans)

    marks: list[RhythmMark] = []
    for stem in stems:
        x = (stem.x0 + stem.x1) / 2
        end = stem.bottom if below else stem.top
        covering = {
            round(b.top)
            for b in beams
            if b.x0 - 2 <= x <= b.x1 + 2
            and b.bottom >= stem.top - 0.2 * spacing
            and b.top <= stem.bottom + 0.2 * spacing
        }
        if covering:
            units: int | None = BEAM_UNITS.get(len(covering))
        else:
            flags = [
                FLAG_UNITS[c.text]
                for c in flag_chars
                if -0.5 * spacing <= c.x0 - x <= 1.0 * spacing and _near(c, end, 1.5 * spacing)
            ]
            if flags:
                units = min(flags)
            else:
                short = (stem.bottom - stem.top) <= 0.7 * typical
                ringed = any(c.x0 - 0.3 * spacing <= x <= c.x1 + 0.3 * spacing for c in rings)
                units = 16 if ringed or (short and not hanging and abs(end - usual_end) <= 0.5 * spacing) else 8
        units = _apply_dot(units, _has_dot(x, stem.top, stem.bottom, dots, spacing))
        if any(abs(t - x) <= 1.5 * spacing for t in tuplet_xs):
            units = None
        marks.append(RhythmMark(x=x, units=units, tuplet=in_triplet(x)))

    staff_center = (top + bottom) / 2
    for char in page.chars:
        if char.text not in REST_UNITS or not (x0 < char.xc < x1):
            continue
        if not _near(char, staff_center, 4 * spacing):
            continue
        rest_ys = glyph_ys(char)
        dotted = _has_dot(char.x1, min(rest_ys) - spacing, max(rest_ys) + spacing, dots, spacing)
        units = _apply_dot(REST_UNITS[char.text], dotted)
        marks.append(RhythmMark(x=char.xc, units=units, is_rest=True, tuplet=in_triplet(char.xc)))
    return sorted(marks, key=lambda m: m.x)

_FLAGS = {1: "\ue241", 2: "\ue243", 3: "\ue245"}

def _rhythm(dark, groups, spacing: float, k: float) -> tuple[list[Segment], list[Segment], list[Char]]:
    """Rhythm drawn with the tab ("tab with stems"), as the shapes a vector PDF has: stems as
    vertical segments; beams and augmentation dots as filled shapes; flags as their music-font
    glyphs. The reader of printed rhythm (rhythm_marks) then works as for a PDF; a bar its marks
    do not add up for (a tuplet, a rest not recognised) keeps the rhythm estimated from the
    spacing."""
    cv2, np = _cv()
    height = dark.shape[0]
    ink = dark.astype(np.uint8)
    tall = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, round(spacing / 2))))
    stems: list[Segment] = []
    shapes: list[Segment] = []
    flags: list[Char] = []
    tops = sorted(round(group[0][0]) for group in groups)
    bottoms = sorted(round(group[-1][0]) for group in groups)
    for group in groups:
        top, bottom = round(group[0][0]), round(group[-1][0])
        x0, x1 = min(line[3] for line in group), max(line[4] for line in group) + 1
        below_end = min([t for t in tops if t > bottom] + [height])
        above_start = max([b for b in bottoms if b < top] + [0])
        # the rhythm zone under the staff (or over it): up to 4.5 spaces away, short of a neighbour
        for y0, y1, below in (
            (bottom + 2, min(round(bottom + 4.5 * spacing), below_end - round(spacing)), True),
            (max(round(top - 4.5 * spacing), above_start + round(spacing)), top - 1, False),
        ):
            if y1 - y0 < spacing:
                continue
            zone = ink[y0:y1, x0:x1]
            lines = tall[y0:y1, x0:x1]
            count, _, stats, _ = cv2.connectedComponentsWithStats(lines, connectivity=8)
            found = []  # (x, top, bottom) in zone pixels
            for sx, sy, sw, sh, _ in stats[1:count]:
                # a stem starts (under the staff) about 2/3 of a space from it, or 5/3 for a half
                # note's shorter one; letters of lyrics further away have strokes as tall
                # (its width counts the columns as tall as the stem: a flag adds shorter ones)
                near = sy if below else (y1 - y0) - (sy + sh)
                heights = lines[sy : sy + sh, sx : sx + sw].sum(axis=0)
                thick = int((heights >= 0.6 * heights.max()).sum())
                if not (thick <= max(3, 0.35 * spacing) and 0.8 * spacing <= sh <= 4 * spacing and near <= 2 * spacing):
                    continue
                column = sx + int(heights.argmax())
                if _alone(zone, column, sy, sy + sh, below, spacing) or (
                    below and _hooked(zone, column, sy, sy + sh, spacing)
                ):
                    found.append((column, sy, sy + sh))
            # a flag's upright part: a short stroke just right of a stem, along its far half
            found = [
                (c, a, b)
                for c, a, b in found
                if not any(
                    0 < c - c2 <= spacing and a >= a2 + 0.5 * spacing and b <= b2 + 2 and b - a <= 1.5 * spacing
                    for c2, a2, b2 in found
                )
            ]
            if not found:
                continue
            rest = zone.copy()
            for column, a, b in found:
                rest[a:b, max(0, column - 2) : column + 3] = 0
            count, labels, stats, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
            for index, (bx, by, bw, bh, area) in enumerate(stats[1:count], start=1):
                fill = area / (bw * bh)
                # (a partial beam, the stub of a 16th beside an 8th, is shorter but touches a stem)
                touching = any(bx - 4 <= c <= bx + bw + 3 for c, _, _ in found)
                wide = bw >= 0.5 * spacing or (touching and bw >= 0.3 * spacing)
                # (not a shape going on from the staff: the lower half of a number on its last line)
                at_edge = by <= 1 if below else by + bh >= (y1 - y0) - 1
                if wide and 0.12 * spacing <= bh <= 1.2 * spacing and fill >= 0.6 and not at_edge:
                    # a beam, or two or three beams run together: one shape per band of full rows
                    rows = (labels[by : by + bh, bx : bx + bw] == index).mean(axis=1) >= 0.5
                    edges = np.flatnonzero(np.diff(np.concatenate(([0], rows.astype(np.int8), [0]))))
                    # back to the stems it was cut from (a partial beam is only that long)
                    left = min([c for c, _, _ in found if bx - 4 <= c <= bx] + [bx])
                    right = max([c + 1 for c, _, _ in found if bx + bw <= c <= bx + bw + 3] + [bx + bw])
                    for a, b in zip(edges[::2], edges[1::2], strict=True):
                        if b - a >= 0.12 * spacing:
                            # as thick as the reader expects: a small print draws it 2 px thick
                            middle, half = y0 + by + (a + b) / 2, min(max(b - a, 0.25 * spacing), 0.4 * spacing) / 2
                            shapes.append(
                                Segment((x0 + left) * k, (x0 + right) * k, (middle - half) * k, (middle + half) * k)
                            )
                elif (
                    0.12 * spacing <= bw <= 0.4 * spacing
                    and 0.12 * spacing <= bh <= 0.4 * spacing
                    and fill >= 0.5
                    and any(c + 3 <= bx <= c + 1.2 * spacing and a <= by + bh / 2 <= b for c, a, b in found)
                    and abs(y0 + by + bh / 2 - (bottom if below else top)) >= 0.6 * spacing
                ):
                    # an augmentation dot: right of a stem, beside it (not a stray bit of
                    # lyrics punctuation under it), away from the staff (not the half of a digit
                    # on the outer line that hangs over it, as tab books print them)
                    shapes.append(_dot(x0 + bx + bw / 2, y0 + by + bh / 2, spacing, k))
                else:
                    flag = _flag_count(labels[by : by + bh, bx : bx + bw] == index, bx, by, found, below, spacing)
                    if flag:
                        column, end = flag[1], flag[2]
                        flags.append(
                            Char(
                                _FLAGS[flag[0]],
                                (x0 + column) * k,
                                (x0 + column + spacing) * k,
                                (y0 + end - spacing / 2) * k,
                                (y0 + end + spacing / 2) * k,
                            )
                        )
            for c, a, b in found:
                stem = Segment((x0 + c) * k, (x0 + c) * k, (y0 + a) * k, (y0 + b) * k)
                # staves close together: the zone under one and the zone over the next overlap
                if not any(abs(o.x0 - stem.x0) <= k and o.top < stem.bottom and stem.top < o.bottom for o in stems):
                    stems.append(stem)
    return stems, shapes, flags

def _dot(x: float, y: float, spacing: float, k: float) -> Segment:
    """An augmentation dot centred at (x, y) pixels, a fifth of a space across: anti-aliasing
    makes its blob look bigger than the dot the reader of printed rhythm expects."""
    r = spacing / 10
    return Segment((x - r) * k, (x + r) * k, (y - r) * k, (y + r) * k)

def _alone(zone, column: int, a: int, b: int, below: bool, spacing: float) -> bool:
    """A stem stands alone: beside its half nearer the staff (a flag is on the other half) the
    columns two and three pixels off are nearly empty, unlike a letter's upright stroke with its
    bowl (a "d", a "b"). Rows where a beam leaves the stem (ink running half a space along
    either side) are left out."""
    _, np = _cv()
    margin, reach = round(spacing / 4), round(spacing / 2)
    half = (a + b) // 2
    # the stem's own columns at its middle (a thick one, 3 px in a Songsterr print, included)
    left = right = column
    while left > 0 and zone[half, left - 1] and column - left < 3:
        left -= 1
    while right < zone.shape[1] - 1 and zone[half, right + 1] and right - column < 3:
        right += 1
    sides = [c for c in (left - 3, left - 2, right + 2, right + 3) if 0 <= c < zone.shape[1]]
    if not sides:
        return True
    start, stop = (a + margin, half) if below else (half, b - margin)
    rows = [
        r
        for r in range(start, max(start + 1, stop))
        if not zone[r, max(0, left - reach) : left].all() and not zone[r, right + 1 : right + 1 + reach].all()
    ]
    return not rows or zone[np.ix_(rows, sides)].mean() < 0.15

def _hooked(zone, column: int, a: int, b: int, spacing: float) -> bool:
    """A short stem under the staff whose flag rises from its far end back to the staff, beside the
    stem's half nearer the staff (as tab books print an 8th): nothing left of the stem, and right of
    it one stroke per column, leaving the stem away from the staff and climbing steadily towards it.
    (Over the staff a bend's curve rising to its arrow would look the same.)
    A letter's bowl beside its stroke ("b") crosses each column twice."""
    _, np = _cv()
    width = zone.shape[1]
    right = column  # the stem's own width, where the flag has not joined it yet
    for near in range(a, a + 3):
        edge = column
        while edge < width - 1 and zone[near, edge + 1] and edge - column < 3:
            edge += 1
        right = max(right, edge)
    left_side = [c for c in (column - 3, column - 2) if 0 <= c < width]
    if left_side and zone[a:b, left_side].mean() >= 0.15:
        return False
    centres = []
    for c in range(right + 1, min(width, right + 1 + round(0.6 * spacing))):
        rows = np.flatnonzero(zone[a:b, c])
        if not len(rows):
            break
        if rows[-1] - rows[0] + 1 != len(rows):
            return False  # two strokes in this column
        centres.append((rows[0] + rows[-1]) / 2)
    if len(centres) < 0.4 * spacing or centres[0] < 0.3 * (b - a):
        return False
    return (
        all(later <= earlier + 1 for earlier, later in itertools.pairwise(centres))
        and centres[-1] < centres[0] - 0.2 * spacing
    )

def _flag_count(mask, bx: int, by: int, stems, below: bool, spacing: float):
    """(flags, stem x, stem end) when the shape ``mask`` (at bx, by in the zone) is the flag of
    a stem: it is joined to the stem near its far end (the bottom of a stem under the staff), and
    reaches right of it. The flags are counted where they cross a column a third of a space
    right of the stem."""
    _, np = _cv()
    h, w = mask.shape
    for column, a, b in stems:
        if not column - 1 <= bx <= column + 3 or w < 0.3 * spacing or not 0.4 * spacing <= h <= 2.5 * spacing:
            continue
        end = b if below else a
        # joined to the stem (the stem's own columns were taken out: its next one), beside the
        # stem's last space, not a letter of the lyrics just past its end
        attach = column + 3 - bx
        if not 0 <= attach < w:
            continue
        joined = by + np.flatnonzero(mask[:, attach])
        if not any(a <= y <= b and abs(y - end) <= spacing for y in joined):
            continue
        if by - spacing <= end <= by + h + spacing:
            probe = min(w - 1, column + round(spacing / 3) - bx)
            crossings = np.flatnonzero(np.diff(np.concatenate(([0], mask[:, probe].astype(np.int8), [0]))) == 1)
            if 1 <= len(crossings) <= 3:
                return len(crossings), column, end
    return None
