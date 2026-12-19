"""Run the unmodified PDF-to-GP5 pipeline locally; never write beside input PDFs.

Optional research dependencies live in .cache/upstream-python. GP5 round-trips
are compared with the same annotated passages as our saved recognition. Bar
counts and estimates are reported separately: a playable GP5 is not accuracy.
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--upstream', type=Path, default=ROOT / '.cache/reference/PDF-to-GP5-full')
    parser.add_argument('--output', type=Path, default=ROOT / 'test-results/upstream-comparison')
    parser.add_argument('--match', default='', help='Optional filename substring')
    parser.add_argument('--retry-failed', action='store_true', help='Keep successful conversions at the same commit and retry failures')
    args = parser.parse_args()
    sys.path[:0] = [str(ROOT / '.cache/upstream-python'), str(args.upstream)]
    import guitarpro
    from app.converter import convert, ConversionOptions, TrackOptions
    from benchmark_scores import evaluate

    args.output.mkdir(parents=True, exist_ok=True)
    scores = args.output / 'scores'
    scores.mkdir(exist_ok=True)
    fixture = json.loads((ROOT / 'tests/fixtures/user-score-reference.json').read_text(encoding='utf8'))
    report = {'upstreamCommit': subprocess.check_output(['git', '-C', str(args.upstream), 'rev-parse', 'HEAD'], text=True).strip(),
              'scope': 'All matching local PDFs; exact accuracy applies only to the annotated passages. No source files are uploaded or modified.',
              'files': []}
    previous = {}
    if args.retry_failed:
        saved_report = json.loads((args.output / 'report.json').read_text(encoding='utf8'))
        assert saved_report['upstreamCommit'] == report['upstreamCommit']
        previous = {r['fileName']:r for r in saved_report['files'] if r.get('ok')}
    for saved in sorted((ROOT / 'test-results/playback-corpus/scores').glob('score-*.json')):
        current = json.loads(saved.read_text(encoding='utf8'))
        if args.match not in current['fileName']: continue
        source = Path(r'D:\yingyong\吉他') / current['fileName']
        data = source.read_bytes()
        before = hashlib.sha256(data).hexdigest()
        if source.name in previous:
            assert previous[source.name]['sourceSha256'] == before
            report['files'].append(previous[source.name])
            continue
        row = {'fileName': source.name, 'sourceSha256': before, 'currentMeasures': len(current['measures'])}
        start = time.monotonic()
        try:
            result = convert(data, ConversionOptions(tracks=(TrackOptions(filename=source.name),)))
            (args.output / (saved.stem + '.gp5')).write_bytes(result.gp5)
            song = guitarpro.parse(io.BytesIO(result.gp5))
            track = song.tracks[0]
            bars = []
            for measure in track.measures:
                beats = []
                for beat in measure.voices[0].beats:
                    if beat.status == guitarpro.models.BeatStatus.empty: continue
                    notes = [{'string': n.string, 'fret': n.value, **({'tie': True} if n.type == guitarpro.models.NoteType.tie else {})} for n in beat.notes]
                    beats.append({'duration': beat.duration.time / 960, 'notes': notes})
                bars.append({'beats': beats, 'confirmed': False, 'status': 'review'})
            doc = {**current, 'recognizer': 'upstream-' + report['upstreamCommit'], 'measures': bars}
            (scores / saved.name).write_text(json.dumps(doc, ensure_ascii=False), encoding='utf8')
            row.update(ok=True, upstreamMeasures=len(bars), conversion=result.report)
        except Exception as exc:
            row.update(ok=False, error=f'{type(exc).__name__}: {exc}')
        row.update(seconds=round(time.monotonic()-start, 2), sourceUnchanged=hashlib.sha256(source.read_bytes()).hexdigest() == before)
        assert row['sourceUnchanged']
        report['files'].append(row)
        (args.output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        print(json.dumps({k:v for k,v in row.items() if k!='conversion'}, ensure_ascii=False), flush=True)
    available = {json.loads(p.read_text(encoding='utf8'))['fileName']:len(json.loads(p.read_text(encoding='utf8'))['measures']) for p in scores.glob('score-*.json')}
    # Out-of-range bars are counted as missing, never shifted to obtain a match.
    cases = [c for c in fixture['cases'] if c['fileName'] in available and c['measure'] <= available[c['fileName']]]
    links = [c for c in fixture.get('linkCases', []) if c['fileName'] in available and c['measure'] <= available[c['fileName']]]
    report['missingReferenceCases'] = [c for c in fixture['cases'] if c not in cases and args.match in c['fileName']]
    report['upstream'] = evaluate(scores, cases, links)
    report['baselineDemo2'] = evaluate(ROOT / 'test-results/baseline-demo2/scores', cases, links)
    (args.output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps({name:report[name]['summary'] for name in ('upstream','baselineDemo2')}, ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()
