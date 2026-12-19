"""Expose every changed musical passage, not just improved selected examples."""
from pathlib import Path
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from benchmark_scores import evaluate


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def signature(bar):
    return [[{'duration':b['duration'],'grace':bool(b.get('grace')),
              'notes':sorted((n['string'],n['fret'],n.get('harmonic',{}).get('type'),n.get('harmonic',{}).get('touch'),bool(n.get('tie'))) for n in b['notes'])}
             for b in voice] for voice in [bar['beats'],*bar.get('voices',[])]]


current = ROOT/'test-results/playback-corpus/scores'
baseline = ROOT/'test-results/baseline-demo2/scores'
fixture = load(ROOT/'tests/fixtures/user-score-reference.json')
report = {'version':load(ROOT/'package.json')['version'],'files':[],
          'scope':'All musical data changes against demo.2; exact accuracy is limited to fixed annotated passages.'}
for path in sorted(current.glob('score-*.json')):
    new, old = load(path),load(baseline/path.name)
    assert new['id']==old['id'] and len(new['measures'])==len(old['measures'])
    changes = [{'measure':a['number'],'page':a['page'],'before':signature(b),'after':signature(a),
                'bbox':a['bbox'],'unresolvedBefore':b.get('unresolved',[]),'unresolvedAfter':a.get('unresolved',[])}
               for a,b in zip(new['measures'],old['measures']) if signature(a)!=signature(b)]
    report['files'].append({'fileName':new['fileName'],'sourceSha256':new['id'],'changedMeasures':changes})
report['current'] = evaluate(current,fixture['cases'],fixture['linkCases'])
report['baseline'] = evaluate(baseline,fixture['cases'],fixture['linkCases'])
report['changedMeasures'] = sum(len(f['changedMeasures']) for f in report['files'])
report['changedScores'] = sum(bool(f['changedMeasures']) for f in report['files'])
report['fixtureSha256'] = hashlib.sha256((ROOT/'tests/fixtures/user-score-reference.json').read_bytes()).hexdigest()
(ROOT/'test-results/recognition-update.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:v for k,v in report.items() if k not in ('files','current','baseline')},ensure_ascii=False))
print(json.dumps({k:report[k]['summary'] for k in ('current','baseline')},ensure_ascii=False))
for f in report['files']:
    if f['changedMeasures']:print(f['fileName'],[b['measure'] for b in f['changedMeasures']])
