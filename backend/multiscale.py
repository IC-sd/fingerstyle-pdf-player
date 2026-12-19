"""Independent render sizes expose OCR disagreements; agreement never confirms a score."""
from collections import Counter
from copy import deepcopy
import json

from recognition_evidence import measure_evidence


def voices(measure):
    return [measure['beats'], *measure.get('voices', [])]


def profile(measure, rhythm_only=False, annotations=True):
    return tuple(tuple((round(b['duration'], 6), b['denominator'], b.get('dots', int(b.get('dotted', False))),
                        () if rhythm_only else tuple(sorted((n['string'], n['fret'], json.dumps(n.get('harmonic'), sort_keys=True), bool(n.get('parenthesized')) if annotations else False, bool(n.get('slide')) if annotations else False) for n in b['notes'])), bool(b.get('grace')))
                       for b in voice) for voice in voices(measure))


def summary(measure):
    def note_text(note):
        text = f"{note['string']}弦{note['fret']}品"
        if harmonic := note.get('harmonic'):
            kind = '自然泛音' if harmonic['type'] == 'natural' else '人工泛音'
            text += f"（{kind}触点{harmonic['touch']:g}）"
        if note.get('parenthesized'): text += '（括号）'
        if note.get('slide'): text += '（滑向下一音）'
        return text

    def beat_text(beat):
        dots = beat.get('dots', int(beat.get('dotted', False)))
        timing = '装饰音 ' if beat.get('grace') else f"{beat['duration']:g}拍[{beat['denominator']}{'.' * dots}] " if beat['duration'] else '时值未知 '
        notes = ','.join(note_text(n) for n in sorted(beat['notes'], key=lambda n: (n['string'], n['fret'])))
        return timing + (notes or ('休止' if beat['duration'] else '待核对'))

    return ' / '.join('；'.join(beat_text(b) for b in voice) for voice in voices(measure)) or '未识别到音符'


def complete(measure):
    meter = measure.get('meter')
    if not meter or not measure['beats']:
        return False
    return all(all(b['duration'] > 0 or b.get('grace') for b in voice)
               and abs(sum(b['duration'] for b in voice) - meter[0]*4/meter[1]) < 1e-5
               for voice in voices(measure))


def supported_read(variants, scales):
    """Accept a more complete render only with independent pitch support.

    Each proposed attack must be seen at the same position on another
    render. Keep every existing attack corroborated by a second read. A
    balanced meter alone is insufficient evidence to change a fret.
    """
    first = variants[0]
    if complete(first) or not first.get('staffGeometry') or any(m.get('voices') for m in variants):
        return None
    rows = first['staffGeometry']['lines']
    gap = (rows[-1] - rows[0]) / 5
    def columns(m):
        return [(b['x'], n['string'], n['fret'], bool(n.get('dead')), n.get('harmonic'))
                for b in m['beats'] for n in b['notes'] if not n.get('inferredContinuation')]
    def seen(note, other):
        return any(abs(note[0]-n[0]) < .35*gap and note[1:] == n[1:] for n in other)
    reads = [columns(m) for m in variants]
    for idx in sorted(range(1, len(variants)), key=lambda i: -scales[i]):
        candidate = variants[idx]
        if not reads[idx] or scales[idx] <= scales[0]:
            continue
        # A clipped parenthesis can erase a whole bar. Require the partial
        # reading to match the full digit, string and location. Tie and
        # duration are checked separately against the preceding bar.
        if not first['beats'] and len(candidate['beats']) == len(reads[idx]) == 1:
            note = candidate['beats'][0]['notes'][0]
            if note.get('parenthesized') and any(
                    u.get('string') == note['string'] and u.get('raw') in (f"({note['fret']}", f"{note['fret']})")
                    and abs(u['bbox'][0]-note['bbox'][0]) < gap*.5 for u in first.get('unresolved', [])):
                return idx
        if not complete(candidate) or not reads[0] or len(variants) < 3:
            continue
        if any(not b['notes'] for m in (candidate, first) for b in m['beats']):
            continue
        others = [r for i, r in enumerate(reads) if i != idx]
        if not all(any(seen(n, r) for r in others) for n in reads[idx]):
            continue
        if any(not seen(n, reads[idx]) and (n[2] != 1 or n[-1] or n[3]
                                           or any(seen(n, r) for r in others[1:])) for n in reads[0]):
            continue
        # A better scan may recover ties elsewhere in a bar with a slide.
        # Keep every slide on its original string and fret.
        if any(b.get('grace') for b in first['beats']) or any(
                not any(abs(b['x']-c['x']) < .35*gap and any(t.get('slide') and t['string']==n['string']
                        and t['fret']==n['fret'] for t in c['notes']) for c in candidate['beats'])
                for b in first['beats'] for n in b['notes'] if n.get('slide')):
            continue
        return idx
    return None


def recover_graces(result, variants):
    """Corroborate a stemless small fret immediately before a normal attack."""
    if result.get('voices') or result.get('rhythmSource') != 'tab':
        return
    beats = result['beats']
    expected = result['meter'][0] * 4 / result['meter'][1]
    if abs(sum(b['duration'] for b in beats) - expected) > 1e-5:
        return
    rows = result['staffGeometry']['lines']
    gap = (rows[-1] - rows[0]) / 5

    def matches(b, source, pitch):
        return abs(b['x']-source['x']) < .25*gap and any(
            n['string'] == pitch['string'] and n['fret'] == pitch['fret'] for n in b['notes'])

    for beat, target in zip(beats, beats[1:]):
        if beat['duration'] or beat.get('grace') or len(beat['notes']) != 1 or not target['duration']:
            continue
        note = beat['notes'][0]
        main = next((n for n in target['notes'] if n['string'] == note['string']), None)
        if (not main or main['fret'] == note['fret'] or note.get('dead') or main.get('dead')
                or note.get('parenthesized') or note.get('harmonic') or note.get('tie')
                or not .8 * gap < target['x'] - beat['x'] < 1.75 * gap):
            continue
        height = note['bbox'][3] - note['bbox'][1]
        if not note.get('slide') and (height > gap * .76 or height >= main['bbox'][3] - main['bbox'][1]):
            continue
        if not any(not a['duration'] and z['duration'] and matches(a, beat, note) and matches(z, target, main)
                   for other in variants if other is not result
                   for a, z in zip(other['beats'], other['beats'][1:])):
            continue
        beat.update(grace=True, denominator=16, dotted=False,
                    rhythmEvidence={'state': 'inferred', 'detail': '两种尺寸均读到同弦无符干小音符，主拍完整，按拍前装饰音试听'})
    # A short slur may be clearer at the other two resolutions. Require
    # both to agree on each endpoint, its string and the slide direction.
    for beat, target in zip(beats, beats[1:]):
        if not beat.get('grace') or len(beat['notes']) != 1 or beat.get('hammerToNext'):
            continue
        note = beat['notes'][0]
        if note.get('slide') or note.get('dead') or note.get('tie'):
            continue
        main = next((n for n in target['notes'] if n['string'] == note['string'] and not n.get('dead')), None)
        if not main or note['fret'] == main['fret']:
            continue
        votes = sum(any(a.get('grace') and len(a['notes']) == 1 and a['notes'][0].get('slide')
                        and matches(a, beat, note) and matches(z, target, main)
                        for a, z in zip(other['beats'], other['beats'][1:]))
                    for other in variants if other is not result and not other.get('voices'))
        if votes >= 2:
            note['slide'] = True
    if complete(result):
        result['issues'] = [s for s in result['issues'] if '符干/符梁不清晰' not in s]


def recover_clipped_harmonics(result, variants):
    # A missing closing angle can discard a harmonic above a perfectly
    # timed bass. Restore the individual note only, keeping all other
    # voices, durations and disagreement warnings on the original read.
    if not result.get('staffGeometry') or result.get('voices'):
        return
    rows = result['staffGeometry']['lines']
    gap = (rows[-1]-rows[0])/5
    for item in result.get('unresolved', []):
        raw, string = item.get('raw',''), item.get('string')
        if not string or '<' not in raw or not raw.partition('<')[2].isdigit():
            continue
        for beat in result['beats']:
            if (not beat['notes'] or not beat['duration'] or any(n['string']==string for n in beat['notes'])
                    or abs(item['bbox'][0]-beat['x'])>.5*gap):
                continue
            candidate = next((n for other in variants if other is not result and not other.get('voices')
                              for b in other['beats'] if abs(b['x']-beat['x'])<.25*gap and b['duration']==beat['duration']
                              for n in b['notes'] if n['string']==string and n.get('harmonic') and n.get('raw')==raw+'>'
                              and abs(n['bbox'][0]-item['bbox'][0])<.2*gap),None)
            if candidate:
                beat['notes'].append(deepcopy(candidate))


def discard_isolated_stem(result, variants):
    # A staff crossing can broaden a bare shaft into an apparent 1. Require
    # two other renderings to read both surrounding frets and nothing between.
    if len(variants) < 3 or result.get('voices') or not result.get('staffGeometry'):
        return
    rows = result['staffGeometry']['lines']
    gap = (rows[-1] - rows[0]) / 5
    for beat in result['beats']:
        if not beat['duration'] or len(beat['notes']) != 3:
            continue
        top, mid, bottom = sorted(beat['notes'], key=lambda n: n['string'])
        if (bottom['string'] - top['string'] != 2 or mid.get('raw') != '1'
                or any(n.get('dead') or n.get('tie') or n.get('harmonic') for n in beat['notes'])):
            continue
        x0, y0, x1, y1 = mid['bbox']
        if x1-x0 >= .23*gap or y1-y0 < .76*gap or abs((x0+x1)/2-beat['x']) > .13*gap:
            continue
        chord = {(n['string'], n.get('raw')) for n in (top, bottom)}
        votes = sum(any(abs(b['x'] - beat['x']) < .2*gap and b['duration'] and len(b['notes']) == 2
                        and {(n['string'], n.get('raw')) for n in b['notes']} == chord
                        for b in other['beats']) for other in variants if other is not result and not other.get('voices'))
        if votes >= 2:
            beat['notes'].remove(mid)


def reconcile(variants, scales, preserve_primary=False):
    signatures = [profile(m, annotations=False) for m in variants]
    counts = Counter(signatures)
    modal, votes = counts.most_common(1)[0]
    chosen = 0
    supported = None if preserve_primary else supported_read(variants, scales)
    if supported is not None:
        chosen = supported
    elif not preserve_primary and votes >= 2 and len(set(profile(m, True) for m in variants)) == 1:
        indexes = [i for i, p in enumerate(signatures) if p == modal]
        chosen = min(indexes, key=lambda i: sum(u.get('category') not in ('link','stem') for u in variants[i].get('unresolved', [])))
    result = variants[chosen]
    # A cleaner render can lose a small star or an open-ended slide. Keep
    # those annotations only on matching, independently read attacks.
    if chosen and not preserve_primary and not result.get('voices') and profile(result)==profile(variants[0]):
        for b,source in zip(result['beats'],variants[0]['beats']):
            def attacks(beat):
                return sorted((n['string'],bool(n.get('dead')),bool(n.get('tie'))) for n in beat['notes'])
            if attacks(b)!=attacks(source):
                continue
            if source.get('percussion') and not b.get('percussion'):
                b['percussion']=source['percussion']
            for note in b['notes']:
                if not note.get('slide') and any(n['string']==note['string'] and n.get('slideDown') for n in source['notes']):
                    note['slideDown']=True
    if not preserve_primary and not complete(result):
        recover_graces(result, variants)
    alternatives = list(dict.fromkeys(summary(m) for m in variants))
    agreement = len({profile(m) for m in variants}) == 1
    if not preserve_primary and not agreement:
        recover_clipped_harmonics(result, variants)
        discard_isolated_stem(result, variants)
    result['scaleCheck'] = {'scales': [round(s, 4) for s in scales], 'selectedScale': round(scales[chosen], 4),
                            'agreement': agreement, 'alternatives': alternatives}
    if not agreement:
        detail = '不同清晰度的数字或时值结果不一致，请对照原谱核对'
        result['issues'] = list(dict.fromkeys([*result['issues'], detail]))
        result.setdefault('unresolved', []).append({'raw': '不同清晰度结果不一致', 'bbox': result['bbox'], 'detail': detail})
    result['status'], result['confirmed'] = 'review', False
    result['evidence'] = measure_evidence(result, 'optical')
    return result
