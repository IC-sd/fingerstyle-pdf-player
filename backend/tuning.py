"""Conservative six-string tuning metadata; MIDI arrays always start at string 1."""
import re

STANDARD_TUNING = [64, 59, 55, 50, 45, 40]
_PITCH = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
_NOTE = r'[A-Ga-g](?:#|b)?[0-8]?'
_CIRCLED = str.maketrans('①②③④⑤⑥♯♭', '123456#b')
_NAMES = {
    'standard': STANDARD_TUNING, 'standard tuning': STANDARD_TUNING,
    'drop d': [64, 59, 55, 50, 45, 38], 'drop c#': [63, 58, 54, 49, 44, 37],
    'drop c': [62, 57, 53, 48, 43, 36], 'drop b': [61, 56, 52, 47, 42, 35],
    'drop a': [59, 54, 50, 45, 40, 33], 'dadgad': [62, 57, 55, 50, 45, 38],
    'open g': [62, 59, 55, 50, 43, 38], 'open d': [62, 57, 54, 50, 45, 38],
    'open e': [64, 59, 56, 52, 47, 40], 'open c': [64, 60, 55, 48, 43, 36],
}


def evidence(state, detail, raw=None):
    return {'state': state, 'detail': detail, **({'raw': raw} if raw else {})}


def note_midi(token, standard):
    match = re.fullmatch(r'([A-Ga-g])([#b]?)([0-8]?)', token)
    pc = (_PITCH[match[1].upper()] + (1 if match[2] == '#' else -1 if match[2] == 'b' else 0)) % 12
    if match[3]:
        # Keep accidentals crossing B/C in their written octave.
        return (int(match[3]) + 1) * 12 + _PITCH[match[1].upper()] + (1 if match[2] == '#' else -1 if match[2] == 'b' else 0)
    return min((m for m in range(28, 89) if m % 12 == pc), key=lambda m: abs(m - standard))


def _order_hint(text):
    if re.search(r'高\s*(?:到|至|→|->|向|[-–])\s*低|high\s*(?:to|->|→|[-–])\s*low|1\s*(?:到|至|→|->|[-–])\s*6', text, re.I):
        return 'high'
    if re.search(r'低\s*(?:到|至|→|->|向|[-–])\s*高|low\s*(?:to|->|→|[-–])\s*high|6\s*(?:到|至|→|->|[-–])\s*1', text, re.I):
        return 'low'
    return None


def detect_tuning(text):
    normalized = text.translate(_CIRCLED)
    lines = normalized.splitlines()
    candidates, problems = [], []

    def add(values, state, detail, raw):
        if len(values) != 6 or any(m < 28 or m > 88 for m in values):
            problems.append('调弦音高超出当前支持范围，请逐弦核对')
        else:
            candidates.append((values, evidence(state, detail, raw)))

    numbered = {}
    raw_numbered = []
    for line in lines:
        for match in re.finditer(r'(?:第\s*|string\s*)?([1-6])\s*(?:弦)?\s*[:=]\s*(' + _NOTE + r')(?![\w#])', line, re.I):
            string, token = int(match[1]), match[2]
            token = token[0].upper() + token[1:]
            numbered.setdefault(string, set()).add(token)
            raw_numbered.append(match[0])
    if numbered:
        if len(numbered) != 6 or any(len(v) != 1 for v in numbered.values()):
            problems.append('弦号调弦标注不完整或互相冲突，请核对六根弦')
        else:
            notes = [next(iter(numbered[s])) for s in range(1, 7)]
            has_octaves = all(re.search(r'\d$', n) for n in notes)
            add([note_midi(n, base) for n, base in zip(notes, STANDARD_TUNING)],
                'explicit' if has_octaves else 'inferred',
                '按弦号与八度读取' if has_octaves else '弦号已明确；八度按民谣吉他推测，请确认', '；'.join(raw_numbered))

    for line in lines:
        if re.search(r'\b(?:tune(?:d)?\s+down\s+(?:1\s*/\s*2|½|half)\s*(?:a\s+)?step|half[- ]step\s+down)\b', line, re.I):
            add([pitch - 1 for pitch in STANDARD_TUNING], 'explicit', '按全弦降低半音标记读取', line.strip())
            continue
        named = re.search(r'\b(?:standard\s+tuning|drop(?:ped)?\s+[A-G](?:#|b)?|open\s+[A-G](?:#|b)?|DADGAD)(?![A-Za-z#])', line, re.I)
        labelled = re.match(r'^\s*(?:tuning|调弦|定弦|afina[cç][aã]o)\s*[:：=\-]?\s*(.*)$', line, re.I)
        value = labelled[1].strip() if labelled else ''
        key = re.sub(r'^dropped\s+', 'drop ', ' '.join(named[0].lower().split())) if named else value.lower()
        if key in _NAMES:
            add(_NAMES[key].copy(), 'explicit', '按调弦名称读取', line.strip())
            continue
        if named:
            problems.append('调弦名称尚未支持，请逐弦核对')
        if not labelled:
            continue
        # Order labels are metadata, never note tokens.
        hint = _order_hint(value)
        value = re.sub(r'[（(\[].*?[）)\]]', ' ', value)
        value = re.sub(r'(?:low\s*(?:to|->|→|[-–])\s*high|high\s*(?:to|->|→|[-–])\s*low|[高低]\s*(?:到|至|→|->|向|[-–])\s*[高低]|[16]\s*(?:到|至|→|->|[-–])\s*[16])', ' ', value, flags=re.I)
        tokens = [t for t in re.split(r'[\s,，;/|]+', value.strip(' :：')) if t]
        if len(tokens) != 6 or not all(re.fullmatch(_NOTE, t) for t in tokens):
            problems.append('调弦文字未能完整解析，请逐弦核对')
            continue
        octaves = all(re.search(r'\d$', n) for n in tokens)
        if octaves and not hint:
            values = [note_midi(n, 40) for n in tokens]
            if all(a < b for a, b in zip(values, values[1:])): hint = 'low'
            elif all(a > b for a, b in zip(values, values[1:])): hint = 'high'
            else:
                problems.append('带八度调弦列表的弦序不明确，请改为逐弦输入')
                continue
        if hint:
            ordered = tokens[::-1] if hint == 'low' else tokens
        else:
            def cost(notes):
                values = [note_midi(n, base) for n, base in zip(notes, STANDARD_TUNING)]
                return sum(abs(m - s) for m, s in zip(values, STANDARD_TUNING)) + sum(12 for a, b in zip(values, values[1:]) if a <= b)
            ordered = min((tokens, tokens[::-1]), key=cost)
        add([note_midi(n, base) for n, base in zip(ordered, STANDARD_TUNING)],
            'explicit' if octaves else 'inferred',
            '按八度及列表顺序读取' if octaves else '缺少八度或明确弦序，已生成建议，请逐弦确认', line.strip())

    changes = list(re.finditer(r'((?:[1-6]\s*弦\s*[、，,\s]*)+)(降|升)\s*(\d+)\s*半音', normalized))
    if changes:
        values = STANDARD_TUNING.copy()
        for change in changes:
            delta = int(change[3]) * (-1 if change[2] == '降' else 1)
            for string in re.findall(r'([1-6])\s*弦', change[1]): values[int(string) - 1] += delta
        add(values, 'inferred', '按相对标准调弦的升降半音说明生成，请确认基准', '；'.join(m[0] for m in changes))

    distinct = {tuple(values) for values, _ in candidates}
    if len(distinct) > 1:
        problems.append('发现互相冲突的调弦标注，请逐弦确认；当前暂用标准调弦')
    if len(distinct) == 1 and not problems:
        values, basis = next((c for c in candidates if c[1]['state'] == 'explicit'), candidates[0])
        needs_confirmation = basis['state'] != 'explicit' or values != STANDARD_TUNING
        return values, basis, ['识别到调弦标注，请核对各弦音高后确认'] if needs_confirmation else []
    detail = '；'.join(dict.fromkeys(problems)) if problems else '未找到明确调弦，暂用标准调弦，请核对'
    return STANDARD_TUNING.copy(), evidence('missing', detail), [detail]
