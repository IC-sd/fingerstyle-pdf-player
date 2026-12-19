"""Compare independent image-PDF passages with a hand-read visual reference.

Failures remain visible audit findings; these drafts are never auto-confirmed.
"""
from pathlib import Path
import json
ROOT = Path(__file__).resolve().parents[1]
output = ROOT / 'test-results/audit'
refs = [
    ('score-06', 0, [.75, .25, .5, .5, .5, .25, .25, .5, .5],
     [[(1, 2), (6, 3)], [(2, 3)], [(1, 3)], [(1, 2)], [(1, 2), (6, 3)], [(3, 4)], [(2, 3)], [(1, 2)], [(1, 0)]]),
    ('score-10', 3, [.5] * 8,
     [[(2, 0)], [(3, 2)], [(1, 0)], [(3, 2)], [(2, 0)], [(3, 2)], [(4, 2)], [(3, 2)]]),
    ('score-23', 0, [1, .5, .5, .5, .5, .5, .5],
     [[], [], [(4,0)], [(4,0)], [(4,2)], [(3,0)], [(3,2)]]),
    ('score-23', 1, [.5] * 8,
     [[(2,0),(5,3)], [], [], [(1,0)], [(3,2),(4,0)], [], [], [(2,3)]]),
]
records = []
for key, index, rhythm, notes in refs:
    doc = json.loads((output / f'{key}.json').read_text(encoding='utf8'))
    bar = doc['measures'][index]
    actual_notes = [sorted((n['string'], n['fret']) for n in b['notes']) for b in bar['beats']]
    actual_rhythm = [b['duration'] for b in bar['beats']]
    record = {'name': doc['fileName'], 'measure': index + 1, 'expectedNotes': notes, 'actualNotes': actual_notes,
              'expectedDurations': rhythm, 'actualDurations': actual_rhythm,
              'notesMatch': notes == actual_notes, 'rhythmMatch': rhythm == actual_rhythm,
              'requiresConfirmation': bar['status'] == 'review' and not bar['confirmed']}
    assert record['requiresConfirmation']
    records.append(record)
(output / 'image-reference.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf8')
print(json.dumps([{k: v for k, v in r.items() if k in ('measure', 'notesMatch', 'rhythmMatch', 'requiresConfirmation')} for r in records]))
