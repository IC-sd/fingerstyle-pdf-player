"""Conservative vector TAB recognizer. Source PDFs are opened read-only."""
from __future__ import annotations

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
import sys

import fitz
from raster import locate_measures, detect_layout
from tuning import STANDARD_TUNING, detect_tuning, evidence
from recognition_evidence import resolve_parentheses, measure_evidence, artificial_harmonic_issue

VERSION = "tab-omr-1.21"


def spans_of(page):
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    spans = []
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                runs = []
                for char in span.get('chars', []):
                    # A PDF text span may contain a vertical chord ("22").
                    # Split by character baseline before any string filtering;
                    # adjacent characters on one baseline still form 12/2<14>.
                    if not runs or abs(char['origin'][1]-runs[-1][0]['origin'][1]) > max(.5, span['size']*.2):
                        runs.append([])
                    runs[-1].append(char)
                for chars in runs:
                    box = (min(c['bbox'][0] for c in chars), min(c['bbox'][1] for c in chars),
                           max(c['bbox'][2] for c in chars), max(c['bbox'][3] for c in chars))
                    spans.append({**span, 'chars': chars, 'text': ''.join(c['c'] for c in chars),
                                  'origin': chars[0]['origin'], 'bbox': box})
    return spans


def center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def detect_staffs(drawings, width):
    segments = []
    for drawing in drawings:
        for item in drawing["items"]:
            if item[0] == "l":
                a, b = item[1:3]
                # Frets interrupt staff lines. A crowded row can contain no
                # single segment as long as 8% of the page width.
                if abs(a.y - b.y) < width * 0.00002 and abs(a.x - b.x) > width * 0.005:
                    segments.append((a.y, min(a.x, b.x), max(a.x, b.x)))
    ys = []
    for y in sorted(s[0] for s in segments):
        if not ys or y - ys[-1] > width * 0.00015:
            ys.append(y)
    # Retain rows with substantial combined horizontal coverage, rather than
    # requiring one uninterrupted line. Exclude small symbol/beam fragments.
    ys = [y for y in ys if sum(s[2] - s[1] for s in segments if abs(s[0] - y) < width * .00015) > width * .3]
    staffs = []
    i = 0
    while i + 5 < len(ys):
        rows = ys[i:i + 6]
        gaps = [rows[j + 1] - rows[j] for j in range(5)]
        gap = sum(gaps) / 5
        if width * 0.002 < gap < width * 0.04 and max(gaps) - min(gaps) < gap * 0.08:
            lines = [s for s in segments if any(abs(s[0] - y) < gap * 0.08 for y in rows)]
            left, right = min(s[1] for s in lines), max(s[2] for s in lines)
            if right - left > width * 0.3:
                staffs.append({"ys": rows, "gap": gap, "left": left, "right": right})
                i += 6
                continue
        i += 1
    return staffs


def bar_boundaries(staff, drawings):
    top, bottom, gap = staff["ys"][0], staff["ys"][-1], staff["gap"]
    positions = [staff["left"], staff["right"]]
    for drawing in drawings:
        for item in drawing["items"]:
            if item[0] == "l":
                a, b = item[1:3]
                if abs(a.x - b.x) < gap * 0.12 and abs(min(a.y, b.y) - top) < gap * .2 and abs(max(a.y, b.y) - bottom) < gap * .2:
                    positions.append((a.x + b.x) / 2)
            elif item[0] == "re":
                r = item[1]
                if r.width < gap * 0.4 and abs(r.y0 - top) < gap * 0.2 and abs(r.y1 - bottom) < gap * 0.2:
                    positions.append((r.x0 + r.x1) / 2)
    merged = []
    for x in sorted(x for x in positions if staff["left"] - gap < x < staff["right"] + gap):
        if not merged or x - merged[-1] > gap * 0.5:
            merged.append(x)
        else:
            merged[-1] = (merged[-1] + x) / 2
    return merged


def note_tokens(staff, spans, early_stems=()):
    gap, ys = staff["gap"], staff["ys"]
    # Some exporters split 0<12> into digit, space and touch spans. Join only
    # an immediately adjacent touch on the same string; never across beats.
    spans = [dict(s) for s in spans]
    consumed = set()
    for i, span in enumerate(spans):
        if not re.fullmatch(r'\d{1,2}', span['text'].strip()): continue
        x, y = center(span['bbox'])
        for j, following in enumerate(spans):
            if j in consumed or not re.fullmatch(r'<[\d.]+>', following['text'].strip()): continue
            box = following['bbox']
            if 0 <= box[0] - span['bbox'][2] < gap * .6 and abs(center(box)[1] - y) < gap * .25:
                span['text'] = span['text'].strip() + following['text'].strip()
                span['bbox'] = (span['bbox'][0], min(span['bbox'][1], box[1]), box[2], max(span['bbox'][3], box[3]))
                consumed.add(j)
                break
    tokens = []
    for i, span in enumerate(spans):
        if i in consumed: continue
        text = span["text"].strip()
        x, y = center(span["bbox"])
        rests = [ord(c) - 0xE4E3 for c in text if 0xE4E3 <= ord(c) <= 0xE4E9]
        if rests and staff['left'] < x < staff['right'] and ys[0] - gap < y < ys[-1] + gap * 3:
            tokens.append({'string': 0, 'fret': None, 'bbox': list(span['bbox']), 'x': x, 'rest': 2 ** rests[0]})
            continue
        nearest = min(range(6), key=lambda n: abs(ys[n] - y))
        # Keep an unsplittable tall numeric span as an ambiguity, even when
        # its combined centre falls between strings. Never turn it into a fret.
        if (staff['left'] + gap*2 < x < staff['right'] and ys[0]-gap*.3 <= y <= ys[-1]+gap*.3
                and re.fullmatch(r'\(?\d+\)?', text, flags=re.ASCII)
                and span['bbox'][3]-span['bbox'][1] > gap*1.5):
            tokens.append({'string': nearest+1, 'fret': None, 'bbox': list(span['bbox']), 'x': x,
                           'raw': text, 'unsupported': '数字位置存在歧义'})
            continue
        # A system without a repeated TAB clef can begin inside the usual
        # header margin. Require a matching rhythm stem before admitting it.
        early = any(abs(stem-x) < .25*gap for stem in early_stems)
        if not staff["left"] + gap * (.55 if early else 2) < x < staff["right"] or abs(ys[nearest] - y) > gap * 0.32:
            continue
        base = {"string": nearest + 1, "bbox": list(span["bbox"]), "x": x, "raw": text}
        if re.fullmatch(r"\(?\d+\)?", text, flags=re.ASCII) and (len(text.strip('()')) > 2 or int(text.strip('()')) > 24):
            tokens.append({**base, 'fret': None, 'unsupported': f'数字 {text} 超出 0–24 品或粘连，保留原位置，请校正'})
        elif re.fullmatch(r"\d{1,2}", text, flags=re.ASCII) and span["bbox"][3] - span["bbox"][1] > gap * 1.5:
            tokens.append({**base, "fret": None, "unsupported": "数字位置存在歧义"})
        elif re.fullmatch(r"\d{1,2}", text, flags=re.ASCII) and int(text) <= 24:
            tokens.append({**base, "fret": int(text)})
        elif text in ('X', 'x'):
            tokens.append({'string': nearest + 1, 'fret': 0, 'bbox': list(span['bbox']), 'x': x, 'dead': True})
        elif (match := re.fullmatch(r'\((\d{1,2})\)', text)) and int(match[1]) <= 24:
            tokens.append({**base, 'fret': int(match[1]), 'parenthesized': True})
        elif (match := re.fullmatch(r'(\d{1,2})?<([\d.]+)>', text)):
            fret, touch = int(match[1] or round(float(match[2]))), float(match[2])
            harmonic = {'type': 'artificial' if match[1] else 'natural', 'touch': touch - fret if match[1] else touch}
            if fret > 24 or not 2.4 <= harmonic['touch'] <= 24:
                tokens.append({**base, 'fret': None, 'unsupported': f'泛音 {text} 的品位或触点需校正'})
            else:
                tokens.append({**base, 'fret': fret, 'x': span['bbox'][0] + gap * .3 if match[1] else x, 'harmonic': harmonic})
        elif re.search(r'\d', text) and any(c in text for c in '()<>'):
            tokens.append({**base, 'fret': None, 'unsupported': f'数字标记 {text} 不完整，请核对'})
    return sorted(tokens, key=lambda t: t["x"])


def rhythm_for(x, staff, drawings, spans):
    gap, top, bottom = staff["gap"], staff["ys"][0], staff["ys"][-1]
    stems = []
    for drawing in drawings:
        rect = drawing['rect']
        # Some PDF print drivers encode stems as narrow filled rectangles.
        if (drawing.get('fill') is not None and .02*gap < rect.width < .15*gap
                and abs((rect.x0+rect.x1)/2-x) < .25*gap
                and top - .2*gap <= rect.y0 <= bottom + gap
                and bottom + 1.5*gap < rect.y1 < bottom + 3.5*gap):
            stems.append(((rect.x0+rect.x1)/2, rect.y1))
        for item in drawing["items"]:
            if item[0] != "l":
                continue
            a, b = item[1:3]
            if abs(a.x - b.x) < gap * 0.04 and abs(a.x - x) < gap * 0.4:
                lo, hi = min(a.y, b.y), max(a.y, b.y)
                if top - gap * 0.2 <= lo <= bottom + gap * 1.2 and hi > bottom + gap * 0.6 and hi - lo > gap:
                    stems.append((a.x, hi))
    if not stems:
        return None, "未找到可识别的节奏符干"
    stem_x, stem_end = max(stems, key=lambda s: s[1])
    beam_ys = []
    for drawing in drawings:
        r = drawing["rect"]
        if (drawing.get("fill") is not None and r.width > gap * 0.5 and gap * 0.08 < r.height < gap * 0.9
                and not any(item[0]=='c' for item in drawing['items'])):
            if r.x0 - gap * 0.12 <= stem_x <= r.x1 + gap * 0.12 and bottom + gap * 0.3 < r.y0 <= stem_end + gap * 0.2:
                if stem_end - r.y1 < gap * 1.8:
                    beam_ys.append((r.y0 + r.y1) / 2)
    bands = []
    for y in sorted(beam_ys):
        if not bands or y - bands[-1] > gap * 0.2:
            bands.append(y)
    flags = []
    dots = 0
    for span in spans:
        cx, cy = center(span["bbox"])
        if abs(cx - stem_x) < gap * 1.3 and top - gap < cy < stem_end + gap:
            text = span["text"]
            if any(0xE240 <= ord(c) <= 0xE24F for c in text):
                flags.extend(c for c in text if 0xE240 <= ord(c) <= 0xE24F)
            if "\ue1e7" in text:
                dots += text.count("\ue1e7")
    beams = len(bands)
    if flags:
        beams = max(beams, 1 + (ord(flags[0]) - 0xE240) // 2)
    if beams > 3 or dots > 1:
        return None, "暂不支持该节奏组合"
    value = Fraction(1, 2 ** beams) * (Fraction(3, 2) if dots else 1)
    return {"duration": float(value), "denominator": 4 * 2 ** beams, "dotted": bool(dots)}, None


def mark_vector_graces(beats, gap, drawings, spans):
    """Small unstemmmed digits lead into the next same-string note.

    PDF-to-GP5's engraved TAB reader uses size and the next column for grace
    attachment. Here also require a printed H/P/slide or connecting curve;
    unmatched small digits are retained as unknown timing, never discarded.
    """
    from recognition_evidence import has_tie_arc
    changed=False
    for beat, following in zip(beats, beats[1:]):
        if beat['duration'] or not beat['notes'] or following['duration']<=0 or not 0<following['x']-beat['x']<gap*2:continue
        valid=True
        for note in beat['notes']:
            main=next((n for n in following['notes'] if n['string']==note['string'] and not n.get('dead')),None)
            if not main or note.get('dead') or note.get('parenthesized') or note.get('harmonic'):valid=False;break
            height=note['bbox'][3]-note['bbox'][1];main_height=main['bbox'][3]-main['bbox'][1]
            # Fitz font boxes have integer point sizes (6/7 is common in GP
            # exports); the upstream .85 threshold uses actual glyph ink.
            if height>main_height*.88 or main_height-height<.5:valid=False;break
            mid=(beat['x']+following['x'])/2
            label=any(s['text'].strip() in ('H','P','sl.') and abs(center(s['bbox'])[0]-mid)<gap for s in spans)
            if not label and not has_tie_arc(drawings,note,main,gap):valid=False;break
        if valid:
            beat.update(grace=True,denominator=16,dotted=False,rhythmEvidence=evidence('inferred','小号品位无独立符干；同弦下一拍及技巧标记共同确定拍前装饰音'))
            changed=True
    return changed



def parse_page(page, page_index, start_index, meter, image_staffs=None):
    spans, drawings = spans_of(page), page.get_drawings()
    render_cache = {}
    staffs = detect_staffs(drawings, page.rect.width)
    measures = []
    for staff_index, staff in enumerate(staffs):
        gap = staff["gap"]
        rhythm_drawings = [d for d in drawings if d["rect"].y1 >= staff["ys"][0] - gap and d["rect"].y0 <= staff["ys"][-1] + gap * 5]
        staff_spans = [s for s in spans if staff["ys"][0] - gap * 3 <= center(s["bbox"])[1] <= staff["ys"][-1] + gap * 5]
        signature = [ord(c) - 0xE080 for s in sorted(staff_spans, key=lambda s: s['bbox'][1]) for c in s['text'] if 0xE080 <= ord(c) <= 0xE089]
        if len(signature) >= 2 and signature[0] > 0 and signature[1] in (2, 4, 8, 16): meter = (signature[0], signature[1])
        early_stems = [a.x for drawing in rhythm_drawings for kind, *points in drawing['items']
                       if kind == 'l' for a, z in [points[:2]]
                       if staff['left'] < a.x < staff['left']+2.3*gap and abs(a.x-z.x) < gap*.04
                       and staff['ys'][-1]+gap*1.5 < max(a.y,z.y) < staff['ys'][-1]+gap*3.5
                       and abs(a.y-z.y) > gap*.8]
        boundaries, tokens = bar_boundaries(staff, drawings), note_tokens(staff, spans, early_stems)
        from symbols import outlined_rests
        for rest in outlined_rests(page, staff, rhythm_drawings):
            if not any(abs(token['x']-rest['x']) < gap*.7 for token in tokens):
                tokens.append(rest)
        tokens.sort(key=lambda token: token['x'])
        for left, right in zip(boundaries, boundaries[1:]):
            if right - left < gap * 3:
                continue
            problems = []
            if any(s['text'].strip() == 'P.M.' for s in staff_spans):
                problems.append('闷音作用范围需核对，可在对应拍组填写 PM')
            groups = []
            for token in (t for t in tokens if left + gap * 0.35 < t["x"] < right - gap * 0.25):
                if not groups or token["x"] - groups[-1][0]["x"] > gap * 0.55:
                    groups.append([token])
                else:
                    groups[-1].append(token)
            beats, unresolved = [], []
            offset = 0.0
            for group in groups:
                x = sum(t["x"] for t in group) / len(group)
                rests = [t for t in group if t.get('rest')]
                if rests:
                    denominator = rests[0]['rest']
                    dotted = any('\ue1e7' in s['text'] and 0 < center(s['bbox'])[0] - x < gap * 1.5 and abs(center(s['bbox'])[1] - center(rests[0]['bbox'])[1]) < gap for s in staff_spans)
                    rhythm, problem = {'duration': 4 / denominator * (1.5 if dotted else 1), 'denominator': denominator, 'dotted': dotted}, None
                else:
                    rhythm, problem = rhythm_for(x, staff, rhythm_drawings, staff_spans)
                if problem:
                    problems.append(problem)
                for token in group:
                    if token.get('unsupported'):
                        problems.append(token['unsupported'])
                        unresolved.append({'raw': token.get('raw', ''), 'bbox': token['bbox'], 'string': token['string'], 'detail': token['unsupported']})
                notes = [{k: v for k, v in t.items() if k in ('string', 'fret', 'bbox', 'dead', 'tie', 'harmonic', 'raw', 'parenthesized')} for t in group if t['fret'] is not None]
                if len({n["string"] for n in notes}) != len(notes):
                    problems.append("同弦音符分组存在歧义")
                duration = rhythm["duration"] if rhythm else 0
                beats.append({"offset": offset, "duration": duration, "denominator": rhythm["denominator"] if rhythm else 4, "dotted": rhythm["dotted"] if rhythm else False, "notes": notes, "x": x, "hammerToNext": False,
                              'rhythmEvidence': evidence('explicit' if rhythm else 'missing', '按节奏符号读取' if rhythm else problem)})
                offset += duration
            local_spans = [s for s in spans if left <= center(s["bbox"])[0] < right and staff["ys"][0] - gap * 3 <= center(s["bbox"])[1] <= staff["ys"][-1] + gap * 4]
            if mark_vector_graces(beats,gap,rhythm_drawings,local_spans) and all(b['duration']>0 or b.get('grace') for b in beats):
                problems=[p for p in problems if p!='未找到可识别的节奏符干']
            for span in local_spans:
                text = span["text"].strip()
                cx, _ = center(span["bbox"])
                if text in ("H", "P") and len(beats) > 1:
                    candidates = [b for b in beats[:-1] if b["x"] <= cx]
                    if candidates:
                        candidates[-1]["hammerToNext"] = True
                elif text == 'P.M.':
                    # A dashed continuation can cover several measures.
                    # Without its endpoint, marking the entire bar is unsafe.
                    problems.append('闷音作用范围需核对，可在对应拍组填写 PM')
                elif text == 'sl.':
                    # A slur above a chord may only join one moving voice.
                    for start, target in zip(beats, beats[1:]):
                        if start['x'] <= cx < target['x']:
                            for note in start['notes']:
                                if not note.get('dead') and any(
                                        t['string'] == note['string'] and t['fret'] != note['fret']
                                        and not t.get('dead') for t in target['notes']):
                                    note['slide'] = True
                            break
                elif text in ('AH', 'A.H.'):
                    issue = artificial_harmonic_issue(span, beats, gap, unresolved)
                    if issue:
                        problems.append(issue['detail'])
                        unresolved.append(issue)
                elif any((0xE4E0 <= ord(c) <= 0xE4FF and not 0xE4E3 <= ord(c) <= 0xE4E9) or 0xE260 <= ord(c) <= 0xE26F for c in text):
                    problems.append("包含暂未恢复的技巧或休止符")
                elif any(0xE880 <= ord(c) <= 0xE88F for c in text):
                    problems.append("包含连音组，需校正")
                elif any(0xEAA0 <= ord(c) <= 0xEABF for c in text):
                    candidates = [b for b in beats if b['x'] >= span['bbox'][0] and b['x'] <= span['bbox'][2] + gap * 2]
                    if candidates and ('\ueaae' in text or '\ueaaf' in text):
                        candidates[0]['stroke'] = 'down' if '\ueaae' in text else 'up'
                    else: problems.append('扫弦方向或位置需核对')
            # Non-Unicode outlined music glyphs cannot be recovered from text.
            # Keep such a score as a draft, including otherwise full bars.
            if not any('\ue06d' in s['text'] for s in staff_spans):
                problems.append('谱面音乐符号以轮廓保存，节奏与技巧需对照确认')
            expected = meter[0] * 4 / meter[1]
            if not beats:
                problems.append("未识别到可播放音符")
            if abs(offset - expected) > 0.001:
                problems.append(f"时值合计 {offset:g} 拍，应为 {expected:g} 拍")
            index = start_index + len(measures)
            structure = {}
            # Change-of-capo instructions can be split into several spans.
            header = sorted([s for s in spans if left <= center(s['bbox'])[0] < right and staff['ys'][0] - gap * 6 <= center(s['bbox'])[1] < staff['ys'][0]], key=lambda s: s['bbox'][0])
            capo_change = None
            for anchor in (s for s in header if '变' in s['text']):
                _, ay = center(anchor['bbox'])
                line = [s for s in header if s['bbox'][0] >= anchor['bbox'][0] and abs(center(s['bbox'])[1] - ay) < gap * .65]
                capo_change = re.search(r'变(?:为|成)?\s*(\d{1,2})\s*品', ' '.join(s['text'] for s in line))
                if capo_change: break
            if capo_change: structure['capo'] = int(capo_change[1])
            for span in local_spans + header:
                if '\ue044' in span['text']:
                    cx, _ = center(span['bbox'])
                    if cx < left + gap * 2: structure['repeatStart'] = True
                    if cx > right - gap * 2: structure['repeatEnd'] = 2
                tempo = re.search(r'=\s*(\d{2,3})', span['text'])
                if tempo: structure['tempo'] = int(tempo[1])
            outlined = not any('\ue06d' in s['text'] for s in staff_spans)
            if outlined:
                for beat in beats:
                    if beat['duration'] > 0: beat['rhythmEvidence'] = evidence('inferred', '音乐符号为轮廓，时值需对照原谱确认')
            measures.append({"id": f"p{page_index + 1}-m{index + 1}", "index": index, "number": index + 1, "page": page_index, "staff": staff_index, "bbox": [left, max(0, staff["ys"][0] - gap * 2), right, min(page.rect.height, staff["ys"][-1] + gap * 4)], "meter": list(meter), "beats": beats, "status": "ready" if not problems else "review", "issues": list(dict.fromkeys(problems)), "confirmed": False, 'source': 'vector', 'unresolved': unresolved,
                             'staffGeometry': {'lines': staff['ys'], 'left': staff['left'], 'right': staff['right']}, **structure})
    if staffs:
        resolve_parentheses(measures, staffs, drawings)
        for measure in measures: measure['evidence'] = measure_evidence(measure, 'vector')
    if not staffs:
        if image_staffs is None: image_staffs = detect_layout(page)
        measures = locate_measures(page, page_index, start_index, meter, image_staffs)
        if measures:
            from optical import recognize_system
            render_cache = {}
            for staff_index, staff in enumerate(image_staffs):
                found = [m for m in measures if m['staff'] == staff_index]
                if found:
                    results = recognize_system(page, staff, found, render_cache)
                    for original, updated in zip(found, results): original.update(updated)
            kept = []
            for measure in measures:
                if not measure.pop('_headerOnly', False): kept.append(measure)
            if len(kept) != len(measures):
                measures = kept
                for local_index, measure in enumerate(measures):
                    index = start_index + local_index
                    measure.update(index=index, number=index + 1, id=f'p{page_index + 1}-m{index + 1}')
    from printed_rhythm import recover_page
    recover_page(page, measures, render_cache)
    if staffs:
        from engraved_tab import read_engraving
        read_engraving(page, measures, staffs, drawings, spans)
    if not staffs:
        from tab_marks import short_ending
        short_ending(page, measures, render_cache)
    from navigation import apply_navigation
    apply_navigation(page, measures, spans)
    return {"index": page_index, "width": page.rect.width, "height": page.rect.height, "kind": "vector" if staffs else "image", "measureIds": [m["id"] for m in measures], '_meter': meter}, measures


def recognize(path, progress=None):
    source = Path(path)
    raw = source.read_bytes()
    pages, measures = [], []
    with fitz.open(stream=raw, filetype="pdf") as document:
        if document.is_encrypted:
            raise ValueError("请先使用无密码的 PDF")
        native_text = "\n".join(p.get_text() for p in document)
        first_staffs = detect_staffs(document[0].get_drawings(), document[0].rect.width)
        first_image_staffs = detect_layout(document[0]) if not first_staffs else None
        from metadata import header_text, detect_capo
        ocr_header = header_text(document[0], first_staffs or first_image_staffs or [])
        from header_marks import printed_settings
        marks = printed_settings(document[0], first_image_staffs)
        settings_issues = []
        extra = []
        if 'bpm' in marks:
            extra.append(f"♩ = {marks['bpm']}")
        if 'capo' in marks:
            extra.append(f"Capo fret {marks['capo']}")
        if 'tuning' in marks:
            extra.append(marks['tuning'])
        # Retain native text priority. Geometrically matched image symbols
        # precede free-form OCR, which can drop '=' or read a digit as 'I'.
        ocr_header = '\n'.join([*extra, ocr_header]).strip()
        all_text = native_text + '\n' + ocr_header
        first_spans = spans_of(document[0])
        tempo_match = re.search(r"=\s*(\d{2,3})", all_text)
        bpm = int(tempo_match.group(1)) if tempo_match else 100
        capo, capo_match, roman_capo = detect_capo(all_text)
        signature = [ord(c) - 0xE080 for s in first_spans for c in s["text"] if 0xE080 <= ord(c) <= 0xE089]
        meter = (signature[0], signature[1]) if len(signature) >= 2 and signature[0] > 0 and signature[1] in (2, 4, 8, 16) else (4, 4)
        if roman_capo: settings_issues.append('变调夹标注含罗马数字或相似字母，请核对品位')
        if capo > 12: settings_issues.append('变调夹品位超出 0–12，请核对')
        if not tempo_match:
            settings_issues.append("未识别原速，请核对 BPM")
        if not any('\ue1d5' in s['text'] for s in first_spans) and 'bpm' not in marks:
            settings_issues.append('速度拍单位未确认，请换算为四分音符 BPM')
        tempos = set(re.findall(r"=\s*(\d{2,3})", all_text))
        if len(tempos) > 1:
            settings_issues.append("原谱存在速度变化，请核对各小节的段落 BPM")
        if len(signature) < 2:
            settings_issues.append("拍号暂按 4/4，请核对")
        tuning, tuning_evidence, tuning_issues = detect_tuning(all_text)
        if ocr_header and detect_tuning(native_text)[1]['state'] == 'missing' and tuning_evidence['state'] != 'missing':
            tuning_evidence['state'] = 'inferred'
            tuning_evidence['detail'] = '由页首图片文字生成调弦建议，请逐弦确认'
            tuning_issues = list(dict.fromkeys([*tuning_issues, '调弦来自图片文字，请核对各弦音高']))
        settings_issues.extend(tuning_issues)
        settings_evidence = {
            'tuning': tuning_evidence,
            'bpm': evidence('explicit' if tempo_match and any('\ue1d5' in s['text'] for s in first_spans) else 'inferred' if tempo_match else 'missing',
                            '按四分音符速度标记读取' if tempo_match and any('\ue1d5' in s['text'] for s in first_spans) else '速度或拍单位需核对', tempo_match[0] if tempo_match else None),
            'meter': evidence('explicit' if len(signature) >= 2 else 'missing', '按拍号标记读取' if len(signature) >= 2 else '未识别拍号，暂按 4/4'),
            'capo': evidence('explicit' if capo_match and not roman_capo and capo_match[0] in native_text else 'inferred', '按变调夹文字读取，请核对图片或罗马数字标注' if capo_match else '未找到变调夹标记，暂按 0 品', capo_match[0] if capo_match else None),
        }
        if marks.get('bpm') == bpm and not re.search(r'=\s*\d{2,3}', native_text):
            settings_evidence['bpm'] = evidence('inferred', '两种尺寸下的四分音符、等号与速度数字一致', f'♩ = {bpm}')
        if marks.get('capo') == capo and not detect_capo(native_text)[1]:
            settings_evidence['capo'] = evidence('inferred', '两种尺寸下的 Capo 标记与品位数字一致', f'Capo fret {capo}')
        for i, page in enumerate(document):
            page_info, page_measures = parse_page(page, i, len(measures), meter, first_image_staffs if i == 0 else None)
            meter = page_info.pop('_meter')
            pages.append(page_info)
            measures.extend(page_measures)
            if progress: progress(i + 1, len(document))
        from links import resolve_document_links
        resolve_document_links({'measures': measures, 'capo': capo}, document)
        navigation = any(t in all_text for t in ("D.S.", "D.C.", "Coda", " 1.", " 2.")) or any(m.get('navigation') or m.get('endings') or m.get('segno') or m.get('coda') for m in measures)
        return {"version": 1, "recognizer": VERSION, "id": hashlib.sha256(raw).hexdigest(), "name": source.stem, "fileName": source.name, "bpm": max(20, min(300, bpm)), "capo": min(12, capo), "tuning": tuning, "letRing": "let ring throughout" in all_text.lower(), "settingsIssues": settings_issues, 'settingsEvidence': settings_evidence, "settingsConfirmed": not settings_issues, "navigationNotice": navigation, "pages": pages, "measures": measures}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        def progress(completed, total):
            print(json.dumps({'progress': True, 'completed': completed, 'total': total, 'message': f'正在识别第 {completed}/{total} 页'}, ensure_ascii=False), flush=True)
        print(json.dumps({"ok": True, "document": recognize(args.pdf, progress)}, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
