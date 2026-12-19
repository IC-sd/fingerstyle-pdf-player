"""A bounded feasibility probe, not a general tablature recognizer.

Extract the first measure of Qing Tian from PDF vector and text coordinates.
Rhythm, tuning and tempo remain human-reviewed inputs for this probe.
"""
import json
from pathlib import Path
import fitz

ROOT = Path(__file__).resolve().parent
SOURCE = next(Path(r"D:\yingyong\吉他").glob("晴天*.pdf"))
with fitz.open(SOURCE) as document:
    page = document[0]
    drawings = page.get_drawings()
    horizontal = []
    for drawing in drawings:
        for item in drawing["items"]:
            if item[0] == "l":
                a, b = item[1:3]
                if abs(a.y - b.y) < 0.01 and abs(a.x - b.x) > 50:
                    horizontal.append((round(a.y, 3), min(a.x, b.x), max(a.x, b.x)))
    heights = sorted(set(h[0] for h in horizontal))
    staff = None
    for i in range(len(heights) - 5):
        candidate = heights[i:i + 6]
        gaps = [candidate[k + 1] - candidate[k] for k in range(5)]
        if 3 < gaps[0] < 15 and max(gaps) - min(gaps) < 0.02:
            staff = candidate
            break
    if staff is None:
        raise RuntimeError("No six-line staff found")
    left = min(h[1] for h in horizontal if h[0] in staff)
    boundaries = []
    for drawing in drawings:
        r = drawing["rect"]
        if r.width < 2 and abs(r.y0 - staff[0]) < 0.1 and abs(r.y1 - staff[-1]) < 0.1:
            if r.x0 > left + 10:
                boundaries.append((r.x0 + r.x1) / 2)
    right = min(boundaries)
    events = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                value = span["text"].strip()
                if not value.isascii() or not value.isdigit():
                    continue
                x0, y0, x1, y1 = span["bbox"]
                x, y = (x0 + x1) / 2, (y0 + y1) / 2
                nearest = min(range(6), key=lambda n: abs(staff[n] - y))
                if left + 20 < x < right and abs(staff[nearest] - y) < 2:
                    string = nearest + 1
                    fret = int(value)
                    events.append({"string": string, "fret": fret, "midi_pitch": [64, 59, 55, 50, 45, 40][nearest] + fret, "bbox_pt": [x0, y0, x1, y1]})
    events.sort(key=lambda e: e["bbox_pt"][0])
    actual = [(e["string"], e["fret"]) for e in events]
    expected = [(4, 2), (3, 0), (2, 3), (3, 0)]
    result = {"source": str(SOURCE), "page": 1, "measure": 1, "staff_y_pt": staff, "measure_x_pt": [left, right], "events": events, "visual_reference": expected, "matches_visual_reference": actual == expected, "limitations": "One measure only. No automatic duration/technique/tempo inference. Standard tuning and zero capo are manually verified for this sample."}
    (ROOT / "vector_probe.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    if actual != expected:
        raise RuntimeError("Extraction differs from visual reference")
