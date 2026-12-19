"""Bind recognition-update evidence to the actual delivered sources and worker."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'release/弦间/resources/app'
OUT = ROOT / 'test-results'
sys.path.insert(0, str(ROOT / 'scripts'))
from benchmark_scores import evaluate


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


version = read(ROOT / 'package.json')['version']
assert version == read(APP / 'package.json')['version']
files = [p for folder in ['src','backend','electron','scripts','docs','dist']
         for p in (ROOT / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
files += [ROOT / name for name in ['package.json','package-lock.json','README.md','THIRD_PARTY.md','requirements.txt','vite.config.ts','tsconfig.json','index.html']]
assert all(digest(p) == digest(APP / p.relative_to(ROOT)) for p in files), 'Stale packaged source'
worker = read(OUT / 'worker-code-verification.json')
assert worker['version'] == version and worker['allMatch']
assert all(digest(ROOT / 'backend' / r['source']) == r['sha256'] for r in worker['records'])
assert digest(APP / 'backend/recognizer/recognizer.exe') == worker['workerSha256']
assert all(digest(p) == digest(APP / 'backend/recognizer' / p.relative_to(ROOT / '.cache/frozen/recognizer'))
           for p in (ROOT / '.cache/frozen/recognizer').rglob('*') if p.is_file())

# Recognition changes are explicit; MIDI routing and samples remain identical.
# The pinned Vite Worklet lifecycle fix receives delayed-start and PCM checks.
baseline = read(OUT / 'baseline-demo2/engine-manifest.json')
changed = [r['path'].replace('\\','/') for r in baseline['files'] if digest(ROOT / r['path']) != r['sha256']]
assert set(changed) == {'backend/recognizer.py','backend/optical.py','electron/library.cjs'}, changed
font = read(ROOT / 'public/soundfont/meta-steel-manifest.json')
assert digest(APP / 'dist/soundfont' / font['file']) == font['sha256']
for name, source in [('PDF-to-GP5-MIT.txt',ROOT/'backend/licenses/PDF-to-GP5-MIT.txt'),
                     (font['licenseFile'],ROOT/'public/soundfont'/font['licenseFile']),
                     ('Sonivox-LICENSE.txt',ROOT/'public/soundfont/Sonivox-LICENSE.txt')]:
    assert digest(APP/'licenses'/name) == digest(source)

audit = read(ROOT / 'research/pdf_audit.json')
expected = {Path(f['source']).name:f['sha256_before'] for f in audit['files']}
assert len(expected) == 26
assert {p.name for p in Path(audit['source']).glob('*.pdf')} == set(expected)
assert all(digest(Path(f['source'])) == f['sha256_before'] for f in audit['files'])
fresh = read(OUT/'playback-corpus/fresh-import-report.json')
assert fresh['version'] == version and fresh['workerSha256'] == worker['workerSha256']
assert {f['name'] for f in fresh['files']} == set(expected)
assert all(f['pass'] and f['sourceUnchanged'] and f['sha256'] == expected[f['name']] for f in fresh['files'])
scores = [read(p) for p in (OUT/'playback-corpus/scores').glob('score-*.json')]
assert {s['fileName'] for s in scores} == set(expected)
for score in scores:
    assert score['recognizer'] == 'tab-omr-1.9' and score['id'] == expected[score['fileName']]
    assert [m['index'] for m in score['measures']] == list(range(len(score['measures'])))
    assert [m['number'] for m in score['measures']] == list(range(1,len(score['measures'])+1))
    assert all(p['measureIds'] == [m['id'] for m in score['measures'] if m['page']==p['index']] for p in score['pages'])
fixture = read(ROOT/'tests/fixtures/user-score-reference.json')
benchmark = evaluate(OUT/'playback-corpus/scores',fixture['cases'],fixture['linkCases'])
assert all(r['notesExact'] and r['rhythmExact'] is not False for r in benchmark['records'])
assert all(r['matches'] for r in benchmark['links'])
units = read(OUT/'playback-corpus/unit-tests.json')
assert units['version'] == version and units['typescript']['passed'] >= 57 and units['python']['passed'] >= 77
assert units['typescript']['failed'] == units['python']['failed'] == 0
assert units['sourceHashes'] and all(digest(ROOT/name) == sha for name,sha in units['sourceHashes'].items()), 'Unit reports refer to earlier sources'
assert f"# pass {units['typescript']['passed']}" in (OUT/'playback-corpus/typescript-tests.tap').read_text(encoding='utf8')
assert f"Ran {units['python']['passed']} tests" in (OUT/'playback-corpus/python-tests.txt').read_text(encoding='utf-8-sig')

frontend = digest(APP/'dist/index.html')
play = read(OUT/'playback-corpus/report.json')
assert play['version'] == version and play['packaged'] and play['workerSha256'] == worker['workerSha256'] and play['frontendSha256'] == frontend
assert {f['name'] for f in play['files']} == set(expected)
assert all(play['checks'].values()) and not play['consoleErrors']
for f in play['files']:
    assert f['pass'] and f['sourceUnchanged'] and f['rawRecognitionUnchangedByListening']
    assert f['individuallyAuditionable'] == f['measures']
    assert {1,(f['measures']+1)//2,f['measures']} <= {p['start'] for p in f['passages']}
    assert all(p['highlighted'] and (p['audible'] or p['restOnly']) and not p.get('failure') for p in f['passages'])
desktop = {}
for name in ['compact-score-package','alphatab-package']:
    report = read(OUT/f'{name}.json')
    assert report['version'] == version and report['packaged'] and report['frontendSha256'] == frontend
    assert report['checks'] and all(report['checks'].values()) and not report['consoleErrors']
    assert not report.get('failure')
    desktop[name] = len(report['checks'])
    if name == 'alphatab-package':
        assert not report.get('error') and report['workletLoadDelayMs'] == 600 and report['checks']['stopWhileWorkletModulePending']
audio = read(OUT/f'continuity/{version}.json')
assert audio['version'] == version and audio['packaged'] and audio['frontendSha256'] == frontend
assert not audio.get('failure') and not audio['errors'] and not audio['routeOverride']
assert audio['callbackCount'] == 0 and audio['metrics']['worklets'] and all(w['state']=='ready' for w in audio['metrics']['worklets'])
assert len(audio['metrics']['pressure']) >= 10
assert audio['seconds'] >= 11 and all(audio[n]['worstLowRmsMs'] < 30 for n in ('silence','relativeSilence'))
assert audio['wavSha256'] == digest(OUT/f'continuity/{version}.wav')
changes = read(OUT/'recognition-update.json')
changed_audio = read(OUT/'changed-bars-playback.json')
assert changed_audio['version'] == version and changed_audio['packaged'] and not changed_audio.get('failure')
assert changed_audio['frontendSha256'] == frontend and changed_audio['workerSha256'] == worker['workerSha256']
assert len(changed_audio['bars']) == changes['changedMeasures'] and not changed_audio['consoleErrors']
assert all(b['audible'] and b['highlighted'] and b['rawUnchanged'] and not b['confirmed'] for b in changed_audio['bars'])
upstream = read(OUT/'upstream-comparison/report.json')
assert len(upstream['files']) == 26 and {f['fileName'] for f in upstream['files']} == set(expected)
assert all(f['sourceUnchanged'] and f['sourceSha256'] == expected[f['fileName']] for f in upstream['files'])
assert sum(f['ok'] for f in upstream['files']) >= 8
result = {'version':version,'verifiedAt':datetime.now(timezone.utc).isoformat(),
          'scope':'Fresh recognition and first/middle/last desktop audio; annotated passages only are accuracy-checked.',
          'packageMatchesWorkspace':True,'verifiedFiles':len(files),'workerMatchesBuild':True,'workerSha256':worker['workerSha256'],
          'changedEngineFiles':changed,'unitTests':units,'files':len(scores),'pages':sum(len(s['pages']) for s in scores),
          'measures':sum(len(s['measures']) for s in scores),'estimatedBars':sum(f['estimatedBars'] for f in play['files']),
          'changedScores':changes['changedScores'],'changedMeasures':changes['changedMeasures'],
          'audiblePassages':sum(p['audible'] for f in play['files'] for p in f['passages']),
          'benchmark':benchmark['summary'],'desktopChecks':desktop,'sourcePdfsUnchanged':True,
          'continuity':{k:audio[k] for k in ('seconds','wavSha256','silence','relativeSilence')},
          'upstreamComparison':{'commit':upstream['upstreamCommit'],'converted':sum(f['ok'] for f in upstream['files']),
                                'scope':upstream['scope'],'summary':upstream['upstream']['summary']}}
(OUT/'recognition-release-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps(result,ensure_ascii=False))
