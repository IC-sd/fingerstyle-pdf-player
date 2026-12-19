"""Read-only corpus audit with reusable recognition JSON and visual evidence."""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from recognizer import recognize


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--keys', nargs='*')
    args = parser.parse_args()
    output = ROOT / 'test-results/audit'
    output.mkdir(parents=True, exist_ok=True)
    files = sorted(Path(r'D:\yingyong\吉他').glob('*.pdf'))
    records = []
    visual_keys = args.keys or ['老人', '诀别', 'Refrain', 'Sacred', 'Sincerely', 'Amnesia', 'Flower', '拼凑', '撒野', 'House']
    for index, source in enumerate(files):
        if args.keys and not any(key in source.name for key in args.keys): continue
        before = hashlib.sha256(source.read_bytes()).hexdigest()
        score = recognize(source)
        key = f'score-{index + 1:02}'
        (output / f'{key}.json').write_text(json.dumps(score, ensure_ascii=False), encoding='utf8')
        record = {'key': key, 'name': source.name, 'source': str(source), 'pages': len(score['pages']),
                  'measures': len(score['measures']), 'ready': sum(m['status'] == 'ready' for m in score['measures']),
                  'bpm': score['bpm'], 'capo': score['capo'], 'settingsIssues': score['settingsIssues'],
                  'sourceUnchanged': before == hashlib.sha256(source.read_bytes()).hexdigest()}
        if any(pattern in source.name for pattern in visual_keys):
            with fitz.open(source) as pdf:
                page = pdf[0]
                scale = min(1.6, 1400 / page.rect.width)
                page.get_pixmap(matrix=fitz.Matrix(scale, scale)).save(output / f'{key}-page1.png')
                for staff in sorted({m['staff'] for m in score['measures'] if m['page'] == 0})[:2]:
                    bars = [m for m in score['measures'] if m['page'] == 0 and m['staff'] == staff]
                    box = fitz.Rect(min(m['bbox'][0] for m in bars) - 4, max(0, min(m['bbox'][1] for m in bars) - 18), max(m['bbox'][2] for m in bars) + 4, min(page.rect.height, max(m['bbox'][3] for m in bars) + 6))
                    scale = min(2.5, 2000 / box.width)
                    page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=box).save(output / f'{key}-row{staff + 1}.png')
        records.append(record)
        print(json.dumps(record, ensure_ascii=False), flush=True)
    if args.keys:
        try: previous=json.loads((output / 'corpus.json').read_text(encoding='utf8'))
        except (OSError,ValueError): previous=[]
        merged={item['key']:item for item in previous}
        merged.update({item['key']:item for item in records})
        manifest=sorted(merged.values(),key=lambda item:item['key'])
    else: manifest=records
    (output / 'corpus.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf8')
    assert records and all(r['sourceUnchanged'] for r in records)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()
