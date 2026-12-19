"""Build an offline comparison of the original TAB and recognized performance."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import re

import fitz


def scores(folder):
    for path in sorted(folder.glob('*.json')):
        if re.fullmatch(r'(score-\d+|[a-f0-9]{64})', path.stem):
            yield json.loads(path.read_text(encoding='utf8'))


def note_text(n):
    text = f"{n['string']}弦" + ('×' if n.get('dead') else str(n['fret']))
    h = n.get('harmonic')
    if h:
        kind = {'artificial': '人工泛音', 'natural': '自然泛音', 'tap': '点泛音'}[h['type']]
        touch = h['touch'] + (0 if h['type'] == 'natural' else n['fret'])
        text += f' {kind} {touch:g}'
    for key, label in [('tie', '续'), ('slideIn', '滑入'), ('slide', '滑'), ('slideDown', '滑出'),
                       ('palmMute', '闷'), ('bendRelease', '推半音回落')]:
        if n.get(key):
            text += ' ' + label
    return text


def rows(m):
    result = []
    for i, voice in enumerate([m['beats'], *m.get('voices', [])]):
        for b in voice:
            duration = '装饰音' if b.get('grace') else str(Fraction(b['duration']).limit_denominator(192)) + ' 拍'
            if m.get('voices'):
                duration = f'{i+1}声部 · ' + duration
            frets = '，'.join(note_text(n) for n in sorted(b['notes'], key=lambda n: n['string']))
            marks = [label for key, label in [('tapping', '点弦'), ('hammerToNext', '击勾弦'),
                     ('palmMute', '闷音'), ('tuplet', '连音')] if b.get(key)]
            if b.get('stroke'):
                marks.append(('下' if b['stroke'] == 'down' else '上') + ('行琶音' if b.get('arpeggio') else '扫'))
            if b.get('percussion'):
                marks.append('打板' if b['percussion'] == 'tap' else '拍弦')
            result.append([duration, frets or ('' if marks else '休止'), ' · '.join(marks)])
    return result


def pitches(m):
    return [[sorted((n['string'], n['fret'], n.get('harmonic', {}).get('touch'), bool(n.get('dead')))
                    for n in b['notes']) for b in voice] for voice in [m['beats'], *m.get('voices', [])]]


def render(doc, old, source, dest):
    file = source / Path(doc['fileName']).name
    if sha256(file.read_bytes()).hexdigest() != doc['id']:
        raise ValueError('Source PDF differs from recognized file ' + str(file))
    data = []
    if old and len(old['measures']) != len(doc['measures']):
        raise ValueError('Bar count changed. Omit --baseline to review this edition.')
    with fitz.open(file) as pdf:
        last = None
        for i, m in enumerate(doc['measures']):
            if last != m['page']:
                last = m['page']
                page = pdf[last]
                display = page.get_displaylist()
            lines = m['staffGeometry']['lines']
            g = (lines[-1] - lines[0]) / 5
            left, _, right, _ = m['bbox']
            rect = fitz.Rect(left-.6*g, lines[0]-4.6*g, right+.6*g, lines[-1]+4.8*g) & page.rect
            scale = min(25/g, 1500/rect.width)
            image = display.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=rect, colorspace=fitz.csGRAY)
            image.save(dest / f'{i}.png')
            before = old['measures'][i] if old else None
            if before and (before['page'], before['staff'], before['bbox']) != (last, m['staff'], m['bbox']):
                raise ValueError('Bar boundaries changed. Omit --baseline to review this edition.')
            current = rows(m)
            prior = rows(before) if before else current
            kind = '音符' if before and pitches(before) != pitches(m) else '奏法' if current != prior else ''
            data.append(dict(page=last+1, staff=m['staff']+1, kind=kind, rows=current,
                             prior=prior if current != prior else []))
    return dict(name=doc['fileName'].removesuffix('.pdf'), id=doc['id'], bars=data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scores', type=Path, required=True)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--source', type=Path, default=Path('D:/yingyong/吉他'))
    parser.add_argument('--out', type=Path, default=Path('test-results'))
    args = parser.parse_args()
    old = {d['id']: d for d in scores(args.baseline)} if args.baseline else {}
    songs = []
    for doc in scores(args.scores):
        if not re.fullmatch('[a-f0-9]{64}', doc['id']):
            raise ValueError('Invalid PDF hash')
        dest = args.out / 'review-images' / doc['id']
        dest.mkdir(parents=True, exist_ok=True)
        songs.append(render(doc, old[doc['id']] if args.baseline else None, args.source, dest))
        print(len(songs), doc['fileName'], flush=True)
    if not songs:
        raise ValueError('No recognized scores')
    template = Path(__file__).with_name('review_performance.html').read_text(encoding='utf8')
    payload = json.dumps(songs, ensure_ascii=False, separators=(',', ':')).replace('<', r'\u003c')
    (args.out / '逐音与技巧对照.html').write_text(template.replace('/*SCORES*/[]', payload), encoding='utf8')


if __name__ == '__main__':
    main()
