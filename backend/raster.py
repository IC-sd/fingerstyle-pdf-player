"""Original, conservative six-line TAB layout detection; no note inference.

Coordinates use PyMuPDF's top-left origin. One page is rasterized at a time.
The detector requires a line through every inter-string gap and rejects long
extensions below the staff, where guitar note stems usually continue.
"""
from __future__ import annotations

from statistics import median

import fitz

DPI = 200
INK = bytes(1 if value < 225 else 0 for value in range(256))


def clusters(values, distance=1):
    groups = []
    for value in values:
        if not groups or value - groups[-1][-1] > distance:
            groups.append([value])
        else:
            groups[-1].append(value)
    return groups


def arpeggio_at(bins, width, x, spaces, gap):
    """An arrow with a wavy tail can put ink in all five string gaps."""
    if gap < 9:
        return False
    radius = round(gap * .38)
    def width_at(y):
        start = y*width+x
        return sum(bins[start-radius:start+radius+1])
    # The arrowhead widens in the first gap, the shaft changes position
    # and thickness below it. Plain and double barlines have straight edges.
    head = [width_at(y) for y in spaces[0]]
    if not head or max(head) < gap*.37 or max(head)-min(head) < gap*.19:
        return False
    wave = 0
    for space in spaces[1:]:
        widths = [width_at(y) for y in space]
        if widths and max(widths)-min(widths) >= max(2, gap*.09):
            wave += 1
    return wave >= 3


def detect_layout(page):
    # Rotated pages need a separate coordinate transform, so do not guess.
    if page.rotation:
        return []
    scale = min(DPI / 72, (19_500_000 / (page.rect.width * page.rect.height)) ** .5)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
    width, height = pix.width, pix.height
    if width * height > 20_000_000:
        return []
    bins = pix.samples.translate(INK)
    pixels = memoryview(bins)
    projection = [sum(pixels[y * width:(y + 1) * width]) for y in range(height)]
    peak = max(projection, default=0)
    if peak < width * .3:
        return []
    bands = clusters([y for y, count in enumerate(projection) if count >= max(width * .3, peak * .58)])
    # Low-resolution scans have thick antialiased rows after rendering. Judge
    # thickness against the inter-string gap, not a fixed PDF-point width.
    bands = [b for b in bands if len(b) <= max(scale * 3.5, 2)]
    lines = [sum(b) / len(b) for b in bands]
    staffs = []
    index = 0
    while index + 5 < len(lines):
        rows = lines[index:index + 6]
        gaps = [b - a for a, b in zip(rows, rows[1:])]
        gap = median(gaps)
        if (not scale * 2 < gap < scale * 18 or max(gaps) - min(gaps) > gap * .2
                or max(len(b) for b in bands[index:index + 6]) > gap * .38):
            index += 1
            continue
        # Endpoints come from ink supported by at least four of the six lines.
        support = [sum(bins[round(y) * width + x] for y in rows) for x in range(width)]
        xs = [x for x, count in enumerate(support) if count >= 4]
        if not xs or xs[-1] - xs[0] < width * .3:
            index += 1
            continue
        left, right = xs[0], xs[-1]
        # Ignore the horizontal line pixels: only the white gaps distinguish
        # a real barline from six horizontally connected black intersections.
        spaces = [range(round(a + max(2, gap * .2)), round(b - max(2, gap * .2)) + 1) for a, b in zip(rows, rows[1:])]
        candidates, arrows = [], []
        for x in range(left, right + 1):
            if not all(sum(bins[y * width + x] for y in ys) >= len(ys) * .88 for ys in spaces):
                continue
            below = range(round(rows[-1] + gap * .35), min(height, round(rows[-1] + gap * 1.3)))
            above = range(max(0, round(rows[0] - gap * 1.3)), round(rows[0] - gap * .35))
            if sum(bins[y * width + x] for y in below) > len(below) * .45:
                continue
            # Long lines between two staves are system connectors, not TAB
            # subdivision boundaries. The outer endpoints are added separately.
            if sum(bins[y * width + x] for y in above) > len(above) * .65:
                continue
            if arpeggio_at(bins, width, x, spaces, gap):
                arrows.append(x / scale)
                continue
            candidates.append(x)
        bars = [left] + [sum(g) / len(g) for g in clusters(candidates, max(2, gap * .3))] + [right]
        merged = []
        for x in sorted(bars):
            if not merged or x - merged[-1] > gap * .8:
                merged.append(x)
        if len(merged) >= 2:
            staffs.append({"ys": [y / scale for y in rows], "gap": gap / scale, "boundaries": [x / scale for x in merged]})
            if arrows:
                staffs[-1]['arrows'] = arrows
        index += 6
    return staffs


def locate_measures(page, page_index, start_index, meter, staffs=None):
    measures = []
    for staff_index, staff in enumerate(detect_layout(page) if staffs is None else staffs):
        gap, rows = staff["gap"], staff["ys"]
        for left, right in zip(staff["boundaries"], staff["boundaries"][1:]):
            if right - left < gap * 3:
                continue
            index = start_index + len(measures)
            measures.append({"id": f"p{page_index + 1}-m{index + 1}", "index": index, "number": index + 1,
                "page": page_index, "staff": staff_index,
                "bbox": [left, max(0, rows[0] - gap * 2), right, min(page.rect.height, rows[-1] + gap * 4)],
                "meter": list(meter), "beats": [], "status": "review", "confirmed": False, "source": "raster",
                'staffGeometry': {'lines': rows, 'left': staff['boundaries'][0], 'right': staff['boundaries'][-1]},
                "issues": ["图片谱仅定位了小节，请核对边界并填写音符与节奏", "拍号暂按默认值，请逐小节核对"]})
    return measures
