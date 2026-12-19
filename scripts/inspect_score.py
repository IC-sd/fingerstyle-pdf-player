"""Inspect original PDF geometry and symbols without changing the source."""
import sys
import json
from pathlib import Path
import fitz
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from recognizer import spans_of, detect_staffs, parse_page
from raster import detect_layout
sys.stdout.reconfigure(encoding='utf8')
source = next(p for p in Path(r'D:\yingyong\吉他').glob('*.pdf') if sys.argv[1] in p.name)
with fitz.open(source) as pdf:
    page = pdf[int(sys.argv[2]) if len(sys.argv) > 2 else 0]
    spans, drawings = spans_of(page), page.get_drawings()
    staffs = detect_staffs(drawings, page.rect.width)
    print(source.name, 'dimensions', page.rect, 'vector staffs', [(s['ys'][0], s['gap']) for s in staffs])
    print('Raster staffs', [(s['ys'][0], s['gap']) for s in detect_layout(page)])
    for index, staff in enumerate(staffs[:3]):
        print('Staff', index)
        for span in spans:
            box = span['bbox']
            if staff['ys'][0] - staff['gap'] * 3 < (box[1] + box[3]) / 2 < staff['ys'][-1] + staff['gap'] * 5:
                text = span['text']
                if not text.isdecimal():
                    print(repr(text), [hex(ord(c)) for c in text], [round(v, 1) for v in box])
    print('Header text:', repr(page.get_text()[:600]))
    if 'Sincerely' in source.name:
        for span in spans:
            if '变' in span['text'] or span['text'] in ('7', '品'):
                print('Capo span', span['text'], span['bbox'])
        for m in parse_page(page, 0, 0, (4, 4))[1]:
            if m['staff'] >= 7 or 'capo' in m:
                print('Actual bar', m['number'], m['staff'], m['bbox'], m.get('capo'), m.get('tempo'))
    if '老人' in source.name:
        rows = {}
        for d in drawings:
            for item in d['items']:
                if item[0] == 'l':
                    a, b = item[1:3]
                    if abs(a.y-b.y) < .1 and abs(a.x-b.x) > page.rect.width * .08:
                        rows.setdefault(round(a.y, 1), []).append(round(abs(a.x-b.x), 1))
        print('Long horizontals:', rows)
        for d in drawings:
            r = d['rect']
            if 2000 < r.x0 < 2300 and 2750 < r.y0 < 2850:
                print('Star candidate', r, d['type'], len(d['items']), d['items'][:4])
    key = next((r['key'] for r in json.loads((ROOT / 'test-results/audit/corpus.json').read_text(encoding='utf8')) if r['name'] == source.name), None)
    if key:
        doc = json.loads((ROOT / f'test-results/audit/{key}.json').read_text(encoding='utf8'))
        for m in doc['measures'][:7]:
            print('m', m['number'], m['status'], m['issues'], [(b['duration'], [(n['string'], n['fret']) for n in b['notes']], {k: v for k, v in b.items() if k in ('stroke','palmMute')}) for b in m['beats']])
