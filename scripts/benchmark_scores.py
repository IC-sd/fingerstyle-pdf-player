"""Compare saved recognition with fixed hand-read passages; report failures as data."""
from pathlib import Path
import argparse
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]


def lcs(left, right):
    row = [0] * (len(right) + 1)
    for a in left:
        previous = 0
        for j, b in enumerate(right, 1):
            old = row[j]
            row[j] = previous + 1 if a == b else max(row[j], row[j - 1])
            previous = old
    return row[-1]


def evaluate(folder, references, link_references=()):
    files = list(folder.glob('score-*.json')) or [p for p in folder.glob('*.json') if len(p.stem) == 64]
    documents = {d['fileName']: d for file in files if (d := json.loads(file.read_text(encoding='utf-8'))).get('measures')}
    records = []
    for case in references:
        doc = documents[case['fileName']]
        bar = doc['measures'][case['measure'] - 1]
        actual = [sorted([[n['string'], n['fret']] for n in b['notes']]) for b in bar['beats']]
        expected = [sorted(group) for group in case['notes']]
        continuations = 0
        if case['mode'] == 'printed-notes':
            # This subset labels only printed fret digits. A blank tied stem
            # has no printed digit or new attack. Keep its count in the report.
            printed = []
            for beat in bar['beats']:
                group = []
                for note in beat['notes']:
                    if note.get('inferredContinuation') and note.get('tie'):
                        continuations += 1
                    else:
                        group.append([note['string'], note['fret']])
                if group: printed.append(sorted(group))
            actual = printed
        expected_notes = [tuple(n) for group in expected for n in group]
        actual_notes = [tuple(n) for group in actual for n in group]
        rhythm = [round(b['duration'], 6) for b in bar['beats']]
        expected_rhythm = [round(v, 6) for v in case['durations']] if case['durations'] is not None else None
        records.append({'fileName': case['fileName'], 'measure': case['measure'], 'mode': case['mode'],
                        'expectedNotes': expected, 'actualNotes': actual, 'notesExact': actual == expected,
                        'unprintedTiedContinuations': continuations,
                        'expectedDurations': expected_rhythm, 'actualDurations': rhythm,
                        'rhythmExact': rhythm == expected_rhythm if expected_rhythm is not None else None,
                        'matchedNotes': lcs(expected_notes, actual_notes), 'expectedNoteCount': len(expected_notes), 'actualNoteCount': len(actual_notes),
                        'status': bar['status'], 'requiresReview': not bar['confirmed'] and (bar['status'] == 'review' or bool(bar.get('unresolved'))),
                        'multiscaleAgreement': bar.get('scaleCheck', {}).get('agreement')})
    matched = sum(r['matchedNotes'] for r in records)
    expected = sum(r['expectedNoteCount'] for r in records)
    actual = sum(r['actualNoteCount'] for r in records)
    full = [r for r in records if r['mode'] == 'full']
    links = []
    for case in link_references:
        bar = documents[case['fileName']]['measures'][case['measure'] - 1]
        note = next((n for n in bar['beats'][case['beat']]['notes'] if n['string'] == case['string'] and n['fret'] == case['fret']), None)
        actual_tie = bool(note and note.get('tie'))
        links.append({**case, 'actualTie': actual_tie, 'matches': actual_tie == case['tie'],
                      'status': bar['status'], 'evidence': note.get('linkEvidence') if note else None})
    return {'summary': {'scores': len({r['fileName'] for r in records}), 'passages': len(records), 'fullPassages': len(full),
                        'fullPassagesExact': sum(r['notesExact'] and r['rhythmExact'] for r in full),
                        'printedNotesOnlyPassages': len(records) - len(full), 'noteSequenceMatched': matched, 'expectedNotes': expected, 'actualNotes': actual,
                        'unprintedTiedContinuations': sum(r['unprintedTiedContinuations'] for r in records),
                        'selectedNotePrecision': matched / actual if actual else 0, 'selectedNoteRecall': matched / expected if expected else 0,
                        'rhythmPassagesExact': sum(r['rhythmExact'] is True for r in full),
                        'linkCases': len(links), 'linkCasesExact': sum(r['matches'] for r in links),
                        'scope': 'Only these fixed annotated passages; not a whole-library accuracy estimate.'}, 'records': records, 'links': links}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scores', type=Path, default=ROOT / 'test-results/audit')
    parser.add_argument('--baseline', type=Path, default=ROOT / 'test-results/baseline-1.3.0/scores')
    args = parser.parse_args()
    fixture = json.loads((ROOT / 'tests/fixtures/user-score-reference.json').read_text(encoding='utf-8'))
    references, links = fixture['cases'], fixture.get('linkCases', [])
    for case in [*references, *links]:
        source = Path(r'D:\yingyong\吉他') / case['fileName']
        assert hashlib.sha256(source.read_bytes()).hexdigest() == case['sourceSha256'], 'Reference PDF changed'
    result = evaluate(args.scores, references, links)
    if args.baseline.exists(): result['baseline'] = evaluate(args.baseline, references, links)
    output = ROOT / 'test-results/recognition-benchmark.json'
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: value['summary'] for key, value in [('current', result), ('baseline', result.get('baseline'))] if value}, ensure_ascii=False))


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    main()
