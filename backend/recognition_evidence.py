"""Keep uncertain notation visible; parentheses alone never establish a tie."""
from math import isfinite
from tuning import evidence


def has_tie_arc(drawings, previous, current, gap):
    left, right = previous['bbox'], current['bbox']
    if (right[0] + right[2]) / 2 <= (left[0] + left[2]) / 2:
        return False
    for drawing in drawings:
        for item in drawing['items']:
            if item[0] != 'c':
                continue
            points = sorted((item[1], item[4]), key=lambda p: p.x)
            a, b = points
            # A connecting curve must span the space between both noteheads;
            # curves belonging to a digit or one parenthesis are too narrow.
            if not (left[0] - gap * .3 <= a.x <= left[2] + gap * .8
                    and right[0] - gap * .8 <= b.x <= right[2] + gap * .3
                    and b.x - a.x > gap * .8):
                continue
            ly, ry = (left[1] + left[3]) / 2, (right[1] + right[3]) / 2
            controls = item[2:4]
            if abs(a.y - ly) < gap * 1.2 and abs(b.y - ry) < gap * 1.2 and abs(a.y - b.y) < gap * .5:
                bend = [p.y - (a.y + b.y) / 2 for p in controls]
                if bend[0] * bend[1] > 0 and gap * .12 < max(abs(v) for v in bend) < gap * 1.5:
                    return True
    return False


def resolve_parentheses(measures, staffs, drawings):
    for staff_index, staff in enumerate(staffs):
        previous, offset = {}, 0
        for measure in (m for m in measures if m['staff'] == staff_index):
            for beat in measure['beats']:
                start = offset + beat['offset']
                if not beat['notes']:
                    previous.clear()
                for note in beat['notes']:
                    prior = previous.get(note['string'])
                    if note.get('parenthesized'):
                        valid = (prior and prior['note']['fret'] == note['fret']
                                 and abs(prior['end'] - start) < .000001
                                 and has_tie_arc(drawings, prior['note'], note, staff['gap']))
                        if valid:
                            note['tie'] = True
                            note['linkEvidence'] = evidence('explicit', '同弦同品前音与连接弧共同确定延音', note.get('raw'))
                        else:
                            detail = f"第 {note['string']} 弦括号音 {note['raw']} 的延音或弱奏含义未确定，请核对；延音可填写 ~"
                            note['linkEvidence'] = evidence('inferred', detail, note.get('raw'))
                            measure['issues'].append(detail)
                            measure.setdefault('unresolved', []).append({'raw': note['raw'], 'bbox': note['bbox'], 'string': note['string'], 'detail': detail, 'category': 'link'})
                    previous[note['string']] = {'note': note, 'end': start + beat['duration']}
            offset += sum(b['duration'] for b in measure['beats'])
            measure['issues'] = list(dict.fromkeys(measure['issues']))
            measure['status'] = 'review' if measure['issues'] else 'ready'


def measure_evidence(measure, source):
    beats = [b for voice in [measure['beats'], *measure.get('voices', [])] for b in voice]
    notes = [n for b in beats for n in b['notes']]
    rhythm_states = [b.get('rhythmEvidence', {}).get('state', 'inferred') for b in beats]
    rhythm_state = 'missing' if not beats or 'missing' in rhythm_states else 'inferred' if 'inferred' in rhythm_states else 'explicit'
    uncertain_pitch = bool(measure.get('unresolved')) or source != 'vector'
    return {
        'pitch': evidence('missing' if not notes else 'inferred' if uncertain_pitch else 'explicit',
                          '图片数字形成的草稿，请逐音核对' if source == 'optical' else '保留原谱数字与位置，歧义处需校正' if uncertain_pitch else '按原谱弦位与品位文字读取'),
        'rhythm': evidence(rhythm_state, '仅保留已识别时值，缺失部分需填写' if rhythm_state == 'missing' else '图形或模型生成的时值草稿，请核对' if rhythm_state == 'inferred' else '按原谱符干、符梁及休止读取'),
    }


def _harmonic_center(box):
    return (box[0]+box[2])/2, (box[1]+box[3])/2


def artificial_harmonic_issue(span, beats, gap, pending=()):
    """Associate AH with a nearby note column, not every note in its bar.

    Ordinary notes can share both the bar and the target chord. Only a valid
    artificial touch in the unambiguous labelled column satisfies the mark;
    a natural harmonic or a harmonic elsewhere cannot hide missing evidence.
    """
    issue = {'raw': span['text'].strip(), 'bbox': list(span['bbox']),
             'detail': '人工泛音触点未恢复，请核对', 'category': 'harmonic'}
    x, _ = _harmonic_center(span['bbox'])
    columns = sorted(((abs(beat['x']-x), beat) for beat in beats), key=lambda item: item[0])
    if not columns or columns[0][0] > gap*1.25:
        return issue
    if len(columns) > 1 and columns[1][0]-columns[0][0] < gap*.2:
        return issue
    target = columns[0][1]
    if any((('<' in item.get('raw', '') or '>' in item.get('raw', '')
             or '泛音' in item.get('detail', ''))
            and abs(_harmonic_center(item['bbox'])[0]-target['x']) <= gap*1.25)
           for item in pending):
        return issue
    for note in target['notes']:
        harmonic = note.get('harmonic') or {}
        touch = harmonic.get('touch')
        if (harmonic.get('type') == 'artificial' and isinstance(touch, (int, float))
                and isfinite(touch) and 2.4 <= touch <= 24):
            return None
    return issue


def refresh_artificial_harmonic_issues(measure):
    """Recheck local AH evidence after visible ties inherit their harmonics."""
    geometry = measure.get("staffGeometry")
    if not geometry:
        return
    gap = (geometry["lines"][-1]-geometry["lines"][0])/5
    pending = measure.get("unresolved", [])
    other = [item for item in pending if item.get("category") != "harmonic"]
    resolved = [item for item in pending if item.get("category") == "harmonic"
                and artificial_harmonic_issue({"text": item["raw"], "bbox": item["bbox"]},
                    measure["beats"], gap, other) is None]
    if not resolved:
        return
    measure["unresolved"] = [item for item in pending if item not in resolved]
    details = {item["detail"] for item in resolved}
    remaining = {item.get("detail") for item in measure["unresolved"]}
    measure["issues"] = [issue for issue in measure["issues"] if issue not in details or issue in remaining]
