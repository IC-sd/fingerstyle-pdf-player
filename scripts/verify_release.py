"""Verify the shipped app, its frozen worker and the read-only validation inputs."""
from pathlib import Path
from datetime import datetime, timezone
import argparse
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'release/弦间/resources/app'
OUT = ROOT / 'test-results'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


parser = argparse.ArgumentParser()
parser.add_argument('--storage-only', action='store_true', help='Verify the storage patch without relabeling prior music-engine test reports')
parser.add_argument('--playback-corpus', action='store_true', help='Verify actual imports and first/middle/last audio for every source PDF')
parser.add_argument('--ui-only', action='store_true', help='Verify UI changes against an unchanged, previously validated music engine')
parser.add_argument('--playback-details', action='store_true', help='Verify compact score UI and recorded playback continuity against unchanged music and recognition code')
parser.add_argument('--recognition-update', action='store_true', help='Verify new recognition with fresh imports, reference comparisons and desktop audio')
parser.add_argument('--safety-update', action='store_true', help='Verify correction protection, precise pause/resume, fresh recognition and delivered desktop audio')
parser.add_argument('--defect-fixes', action='store_true', help='Verify live-speed sustain, stem rejection, local harmonic evidence and final demo.5 regression')
args = parser.parse_args()
selected_modes = (args.storage_only, args.playback_corpus, args.ui_only, args.playback_details,
                  args.recognition_update, args.safety_update, args.defect_fixes)
if sum(selected_modes) > 1:
    parser.error('Choose only one verification mode')
if args.defect_fixes or (read(ROOT / 'package.json')['version'] == '0.1.0-demo.5' and not any(selected_modes)):
    import runpy
    runpy.run_path(str(ROOT / 'scripts/verify_defect_release.py'), run_name='__main__')
    raise SystemExit(0)
if args.safety_update or (read(ROOT / 'package.json')['version'] == '0.1.0-demo.4' and not any(selected_modes)):
    import runpy
    runpy.run_path(str(ROOT / 'scripts/verify_safety_release.py'), run_name='__main__')
    raise SystemExit(0)
if args.recognition_update or (read(ROOT / 'package.json')['version'] == '0.1.0-demo.3'
                               and not any((args.storage_only, args.playback_corpus, args.ui_only, args.playback_details))):
    assert not any((args.storage_only, args.playback_corpus, args.ui_only, args.playback_details))
    import runpy
    runpy.run_path(str(ROOT / 'scripts/verify_recognition_release.py'), run_name='__main__')
    raise SystemExit(0)
version = read(ROOT / 'package.json')['version']
fingerstyle_rhythm = version in ('0.1.0-demo.6', '0.1.0-demo.7', '0.1.0-demo.8', '0.1.0-demo.9', '0.1.0-demo.10', '0.1.0-demo.11', '0.1.0-demo.12', '0.1.0-demo.13', '0.1.0-demo.14') and not any(selected_modes)
if sum((args.storage_only, args.playback_corpus, args.ui_only, args.playback_details)) > 1:
    parser.error('Choose only one verification mode')
if '-demo.' in version and not fingerstyle_rhythm and not any((args.storage_only, args.playback_corpus, args.ui_only, args.playback_details)):
    if version.endswith('-demo.1'):
        args.ui_only = True
    else:
        args.playback_details = True
if not any((args.storage_only, args.ui_only, args.playback_details)) and tuple(map(int, version.split('.')[:2])) >= (1, 5):
    args.playback_corpus = True
assert read(APP / 'package.json')['version'] == version
files = []
for name in ['src', 'backend', 'electron', 'scripts', 'docs', 'dist']:
    files.extend(p for p in (ROOT / name).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
files.extend(ROOT / name for name in ['package.json', 'package-lock.json', 'README.md', 'THIRD_PARTY.md',
                                    'requirements.txt', 'vite.config.ts', 'tsconfig.json', 'index.html'])
for source in files:
    assert digest(source) == digest(APP / source.relative_to(ROOT)), f'Package differs: {source}'
worker = read(OUT / 'worker-code-verification.json')
assert worker['allMatch']
assert worker['version'] == version or (args.ui_only or args.playback_details) and worker['version'] == '1.8.0'
for item in worker['records']:
    assert digest(ROOT / 'backend' / item['source']) == item['sha256']
assert digest(APP / 'backend/recognizer/recognizer.exe') == worker['workerSha256']
frozen_files = [p for p in (ROOT / '.cache/frozen/recognizer').rglob('*') if p.is_file()]
for source in frozen_files:
    assert digest(source) == digest(APP / 'backend/recognizer' / source.relative_to(ROOT / '.cache/frozen/recognizer'))

if fingerstyle_rhythm:
    performance = version.endswith('demo.14')
    body_hits = performance or version.endswith('demo.13')
    engraving = body_hits or version.endswith('demo.12')
    percussion = engraving or version.endswith('demo.11')
    techniques = percussion or version.endswith('demo.10')
    joint = techniques or version.endswith('demo.9')
    expanded = joint or version.endswith('demo.8')
    folder = 'score-playback' if expanded else 'slide-playback' if version.endswith('demo.7') else 'tonight-practice'
    report = read(OUT / folder / 'desktop.json')
    assert report['version'] == version and report['workerSha256'] == worker['workerSha256']
    assert report['frontendSha256'] == digest(APP / 'dist/index.html')
    assert len({f['sha256'] for f in report['files']}) == (19 if performance else 15 if body_hits else 14 if engraving else 12 if techniques else 11 if joint else 9 if expanded else 5)
    if performance:
        assert report['fingerstyle'] and report['halfBend']['peak'] == 0x88000000
        assert report['tappedChord']['harmonic'] == [38,67,72,77]
        assert report['waves']['continuous']['attacks'] == 12
        assert report['tapping']['tapped'] == [0,480,1920,2400]
        for name, n in [('老人と海',30), ('Cry For Me',66), ('追逐水星',44), ('Amnesia',17)]:
            assert next(f for f in report['files'] if name in f['name'])['techniqueRange'] == [n,n+1]
    if techniques:
        if body_hits:
            assert report['broken']['continuous']['attacks'] == 52
            assert report['way']['continuous']['attacks'] == 121 and report['way']['continuous']['bends'] > 0
            assert [r['number'] for r in report['broken']['breaks']] == [65,66,67,68]
            assert all(len(r['drums']) == 7 and len(r['brushes']) == 6 for r in report['broken']['breaks'])
            assert report['way']['repeated'] == [[2160,70],[2400,70],[2640,70]]
            assert report['way']['releaseTick'] == 2640 and report['way']['ending'][-1] == [3600,72]
            for name, count, start in [('Mr. Broken Heart',93,65), ('The Way I Still Love You',76,10)]:
                row = next(f for f in report['files'] if name in f['name'])
                assert not row['estimated'] and row['measures'] == count and row['techniqueRange'] == [start,start+1]
            if not any(f['estimated'] for f in report['files']):
                assert report['reviewFixture']['bar'] == report['reviewNavigation']['target']
        if engraving:
            farewell = report['farewell']
            assert farewell['tripletTicks'] == [1920,2560,3200] and farewell['harmonicKey'] == 72
            assert farewell['arpeggio'] == [[0,38],[60,57],[120,62]]
            assert 0 < farewell['bassEnd'] < 480 and farewell['melodyEnd'] > 960
            assert report['fractures']['ornaments'] == [21,23,61,63]
            assert report['fractures']['slideBars'] == [20,22,60,62]
            assert min(report['fractures']['falls']) > 2 and report['fractures']['drumOnlyTick'] == 720
            for name, count, start in [('诀别书',71,48), ('Fractures',88,21)]:
                row = next(f for f in report['files'] if name in f['name'])
                assert not row['estimated'] and row['measures'] == count and row['techniqueRange'] == [start,start+1]
        if percussion:
            assert len(report['quiet']['drums']) == 9 and report['quiet']['tiedSlideEvents'] > 2
            assert report['quiet']['simultaneousHits'] == 5
            assert min(report['silence']['slideEvents']) > 2
            assert report['silence']['tripletBars'] == [32,68] and report['silence']['drumOnlyTicks'] == [720,2400]
            for name, count, start in [('静悄悄',49,13), ('Silence',76,24)]:
                row = next(f for f in report['files'] if name in f['name'])
                assert not row['estimated'] and row['measures'] == count and row['techniqueRange'] == [start,start+1]
        assert report['tonight']['endingTicks'] == 240 and report['tonight']['harmonicKey'] == 77
        assert report['insomnia']['arpeggio'] == [[0,47],[30,51],[60,54],[90,59],[120,65]]
        assert min(report['insomnia']['slideEvents']) > 2
        for name in ('Call You Tonight','Insomnia失眠症'):
            row = next(f for f in report['files'] if name in f['name'])
            assert not row['estimated'] and row['measures'] == 105
            assert row['techniqueRange'] == ([7,8] if name == 'Call You Tonight' else [3,4])
    if joint:
        assert report['jointHold'] == {'number': 29, 'bassOnlyTick': 1440}
        assert report['fireworksSlide']['number'] == 27 and report['fireworksSlide']['pitchBendEvents'] > 2
        for name, count in [('拼凑的断音',54), ('打上花火',105)]:
            row = next(f for f in report['files'] if name in f['name'])
            assert not row['estimated'] and row['measures'] == count
    for f in report['files']:
        assert f['audibleAndHighlighted' if expanded else 'openingAudibleAndHighlighted']
        assert f['sha256'] == digest(Path(r'D:\yingyong\吉他') / f['name'])
    assert report['opening']['pickupTicks'] == 1920 and report['opening']['firstFullBarTicks'] == 3840
    assert report['opening']['attacksOnSecondString'] == [[4320,61],[4680,60]]
    if expanded or version.endswith('demo.7'):
        assert report['slide']['pitchBendEvents'] > 2 and report['slide']['measure'] == 3
    if expanded:
        assert report['reviewNavigation']['keptRangeAndOriginal'] and report['capoTransition']
        imports = read(OUT / 'playback-corpus/fresh-import-report.json')
        scores = read(OUT / 'transcription.json')
        assert imports['version'] == scores['version'] == version
        assert imports['workerSha256'] == worker['workerSha256']
        assert all(row['pass'] and row['sourceUnchanged'] for row in imports['files'])
        labels = read(ROOT / 'tests/fixtures/score-headers.json')
        ids = {row['sourceSha256'] for row in labels}
        assert ids <= {row['sha256'] for row in imports['files']}
        assert ids == {row['sha256'] for row in scores['files']}
        if joint:
            extra = scores['additional']
            assert {r['sha256'] for r in extra} == {r['sha256'] for r in imports['files']} - ids
            assert all(r['midiAttacks'] and not r['error'] and not r['missing'] for r in extra)
            if techniques:
                assert not next(r for r in extra if 'Insomnia' in r['name'])['estimated']
            if body_hits:
                assert scores['summary']['estimated'] == scores['summary']['unavailable'] == 0
                assert all(not r['estimated'] for r in extra)
            else:
                assert scores['summary']['estimated'] < (63 if engraving else 109 if percussion else 159 if techniques else 279)
            assert all(not r['newGaps'] for r in scores['files'] if 'newGaps' in r)
        if performance:
            rows = scores['files'] + scores['additional']
            checks = read(ROOT / 'tests/fixtures/performance-checks.json')
            assert sum(row['printedGroups'] for row in rows) == len(checks)
            assert sum(row['printedGroups'] > 0 for row in rows) >= 31
            for row in rows:
                assert row['verifiedGuitarAttacks'] > 0
                assert row['verifiedGuitarAttacks'] + row['percussionAttacks'] == row['midiAttacks']
        assert scores['summary']['wholeSongMidi'] == len(ids)
        assert all(r['midiAttacks'] and not r['error'] and not r['headerDifferences'] for r in scores['files'])
        assert all(digest(Path(imports['library']) / (row['sha256'] + '.json')) == row['recognitionSha256']
                   for row in scores['files'] + scores.get('additional', []))
        references = read(OUT / 'recognition-benchmark.json')['summary']
        assert references['fullPassagesExact'] == references['fullPassages'] == 30
        assert references['linkCasesExact'] == references['linkCases'] == 3
        assert references['actualNotes'] == references['noteSequenceMatched'] == references['expectedNotes'] == 293
    print(f"{version}: verified packaged sources, worker and {len(report['files'])} desktop playback checks")
    raise SystemExit(0)

if args.ui_only or args.playback_details:
    # Historical corpus evidence keeps its original version. Music and
    # recognition inputs must match; explicitly allowed presentation changes
    # need fresh desktop and (for playback details) recorded audio evidence.
    baseline_dir = OUT / 'baseline-1.8-ui'
    engine_path = baseline_dir / 'engine-manifest.json'
    previous_path = baseline_dir / 'playback-release-verification.json'
    engine = read(engine_path)
    previous = read(previous_path)
    assert engine['version'] == previous['version'] == '1.8.0'
    assert previous['packageMatchesWorkspace'] and previous['workerMatchesBuild']
    assert previous['embeddedWorkerModulesMatchSource'] == worker['modules']
    assert previous['files'] == 26 and previous['audiblePassages'] == 97
    assert previous['sourcePdfsUnchanged'] and previous['actualGuitarAudioCaptured']
    font = read(ROOT / 'public/soundfont/meta-steel-manifest.json')
    expected_engine = {
        p.relative_to(ROOT).as_posix()
        for name in ['src', 'backend', 'electron']
        for p in (ROOT / name).rglob('*')
        if p.is_file() and '__pycache__' not in p.parts and p != ROOT / 'src/App.vue'
    }
    expected_engine.update(['public/soundfont/meta-steel-manifest.json', f"public/soundfont/{font['file']}"])
    recorded_engine = {item['path'].replace('\\', '/'): item['sha256'] for item in engine['files']}
    assert len(recorded_engine) == len(engine['files'])
    assert set(recorded_engine) == expected_engine, 'Engine manifest must cover exactly the unchanged engine files'
    allowed_changes = {'src/style.css', 'src/components/PdfScore.vue'} if args.playback_details else set()
    changed_engine = []
    for relative, expected_digest in recorded_engine.items():
        if digest(ROOT / relative) != expected_digest:
            assert relative in allowed_changes, f'Engine changed; run full validation: {relative}'
            changed_engine.append(relative)
    assert previous['soundfont']['sha256'] == font['sha256']
    assert {p.name for p in (APP / 'dist/soundfont').glob('*.sf[23]')} == {font['file']}
    assert digest(APP / 'dist/soundfont' / font['file']) == font['sha256']
    assert digest(ROOT / 'public/soundfont' / font['file']) == font['sha256']
    for name, source in [(font['licenseFile'], ROOT / 'public/soundfont' / font['licenseFile']),
                         ('Sonivox-LICENSE.txt', ROOT / 'public/soundfont/Sonivox-LICENSE.txt'),
                         ('PDF-to-GP5-MIT.txt', ROOT / 'backend/licenses/PDF-to-GP5-MIT.txt')]:
        assert digest(APP / 'licenses' / name) == digest(source)
    gui_path = OUT / ('compact-score-package.json' if args.playback_details else 'default-range-package.json')
    gui = read(gui_path)
    assert gui['version'] == version and gui['packaged'] and not gui.get('failure')
    assert version.startswith('0.') and '-demo.' in version
    assert gui['frontendSha256'] == digest(APP / 'dist/index.html')
    required_checks = ({'versionMarkedDemo', 'wholeSongDefaultsOnFourScores', 'compactAt1440And1200',
                        'nativeAudioAndHighlight', 'speedPauseStop', 'manualRangePreservedAcrossViews',
                        'resetWholeSong', 'panelsAndCorrectionControlsAccessible',
                        'sourceAndCacheUnchanged', 'noRendererErrors'} if args.playback_details else
                       {'allCachedScoresDefaultWholeSong', 'importDefaultsWholeSong', 'switchResetsWholeSong',
                        'restartDefaultsWholeSong', 'manualRangePreserved', 'resetWholeSong',
                        'audibleAndHighlighted', 'sourceAndCacheUnchanged', 'versionMarkedDemo'})
    assert required_checks <= set(gui['checks']) and all(gui['checks'].values())
    assert gui['consoleErrors'] == []
    original = read(ROOT / 'research/pdf_audit.json')
    expected_pdfs = {Path(item['source']).name: item['sha256_before'] for item in original['files']}
    assert len(expected_pdfs) == 26
    assert {p.name for p in Path(original['source']).glob('*.pdf')} == set(expected_pdfs)
    assert all(digest(Path(item['source'])) == item['sha256_before'] for item in original['files'])
    scores = [read(p) for p in (OUT / 'playback-corpus/scores').glob('score-*.json')]
    score_by_id = {score['id']: score for score in scores}
    assert len(score_by_id) == len(scores) == 26
    assert all(score['recognizer'] == 'tab-omr-1.8' and score['id'] == expected_pdfs[score['fileName']] for score in scores)
    expected_gui_ids = ({score['id'] for score in scores
                         if any(name in score['fileName'] for name in
                                ['I+Really+Want', 'Call+of+Silence', '晴天', 'Mr. Broken Heart'])}
                        if args.playback_details else set(score_by_id))
    assert len(expected_gui_ids) == (4 if args.playback_details else 26)
    assert len(gui['files']) == len(expected_gui_ids) and {item['id'] for item in gui['files']} == expected_gui_ids
    for item in gui['files']:
        score = score_by_id[item['id']]
        assert item['name'] == score['fileName']
        assert item['measures'] == item['end'] == len(score['measures']) and item['start'] == 1
        if args.playback_details:
            assert item['sourceSha256'] == score['id'] == expected_pdfs[item['name']]
    continuity = None
    player_controls = None
    user_cache = None
    comparisons = []
    if args.playback_details:
        assert len(gui['viewports']) == 2
        assert {(item['viewport']['width'], item['viewport']['height']) for item in gui['viewports']} == {(1440, 960), (1200, 800)}
        for item in gui['viewports']:
            width, height = item['viewport']['width'], item['viewport']['height']
            assert item['score']['y'] <= 122 and item['footer']['height'] <= 86
            assert item['score']['height'] >= height * .72 and item['score']['width'] >= width * .94
            assert item['title']['whiteSpace'] == 'nowrap' and item['title']['textOverflow'] == 'ellipsis'
            assert item['title']['height'] <= 23 and item['controlsInside']
            assert all(item[region]['scrollWidth'] <= item[region]['clientWidth'] + 1 for region in ['header', 'toolbar', 'footer'])
        controls_path = OUT / 'alphatab-package.json'
        controls = read(controls_path)
        assert controls['version'] == version and controls['packaged'] and not controls.get('error')
        assert controls['frontendSha256'] == gui['frontendSha256']
        control_checks = {'digitalSeekWhilePaused', 'digitalSeekWhilePlaying', 'repeatOccurrenceKeepsPdfRange',
                          'countInUsesFixedTempo', 'countInSurvivesTempoModeReload', 'resumeAndStopDuringCountIn',
                          'countInUsesMeter', 'countInCanBeDisabled'}
        assert control_checks == set(controls['checks']) and all(controls['checks'].values())
        assert controls['consoleErrors'] == [] and controls['sourceUnchanged']
        assert len(controls['countInAudibleAtMs']) == 2
        player_controls = {'report': controls_path.relative_to(ROOT).as_posix(),
                           'reportSha256': digest(controls_path), 'checks': controls['checks'],
                           'countIn4of4': controls['countIn4of4'], 'countIn3of4': controls['countIn3of4'],
                           'countInAudibleAtMs': controls['countInAudibleAtMs'], 'sourcePdfUnchanged': True}
        user_path = OUT / 'playback-corpus/user-cache-playback.json'
        user = read(user_path)
        assert user['version'] == version and user['existingUserCache'] and not user.get('failure')
        assert user['frontendSha256'] == gui['frontendSha256']
        assert user['checks'] and all(user['checks'].values()) and user['consoleErrors'] == []
        assert sorted((r['start'], r['end']) for r in user['houseRanges']) == [(1, 100), (1, 126)]
        assert all(r['audible'] and r['noEstimatedTiming'] for r in user['houseRanges'])
        assert sorted(b['bar'] for b in user['houseBars']) == [31, 52, 85, 86, 87, 88, 91, 92, 109]
        assert all(b['audible'] and b['highlighted'] and b['noEstimatedTiming'] for b in user['houseBars'])
        user_cache = {'report': user_path.relative_to(ROOT).as_posix(), 'reportSha256': digest(user_path),
                      'checks': user['checks'], 'houseRanges': user['houseRanges'], 'houseBars': user['houseBars']}
        continuity_path = OUT / 'continuity' / f'{version}.json'
        audio = read(continuity_path)
        assert audio['version'] == audio['label'] == version and audio['packaged']
        assert audio['routeOverride'] is False and not audio.get('failure')
        assert audio['frontendSha256'] == gui['frontendSha256']
        entries = list((APP / 'dist/assets').glob('index-*.js'))
        assert len(entries) == 1 and audio['entrySha256'] == digest(entries[0])
        assert audio['fixture'] == {'measures': 64, 'bpm': 120, 'eighthNoteChords': True, 'rests': 0}
        assert audio['seconds'] >= 10 and audio['sampleRate'] > 0 and audio['channels'] == 2
        assert .001 < audio['rms'] <= audio['peak'] < 1 and audio['highlighted']
        assert audio['errors'] == [] and audio['metrics']['captureErrors'] == []
        assert audio['shippedFilesUnchanged'] and audio['sourcePdfUnchanged']
        # The actual output must be the shipped Worklet path, not the diagnostic
        # route override. A no-rest fixture distinguishes underruns from rests.
        assert audio['metrics']['worklets'] and all(item['state'] == 'ready' for item in audio['metrics']['worklets'])
        assert any(item['state'] == 'running' for item in audio['metrics']['contexts'])
        assert audio['callbackCount'] == 0 and audio['metrics']['callbackTimes'] == []
        pressure = audio['metrics']['pressure']
        assert len(pressure) >= 10 and all(item['duration'] >= 175 for item in pressure)
        assert audio['silence']['threshold'] == 1e-5 and audio['relativeSilence']['threshold'] >= 1e-5
        for name in ['silence', 'relativeSilence']:
            assert 0 <= audio[name]['worstLowRmsMs'] < 30
            assert audio[name]['lowRmsMs'] >= audio[name]['worstLowRmsMs']
            assert all(item['durationMs'] < 30 for item in audio[name]['runs'])
        wav_path = OUT / 'continuity' / f'{version}.wav'
        assert audio['wavSha256'] == digest(wav_path)
        continuity = {'report': continuity_path.relative_to(ROOT).as_posix(), 'reportSha256': digest(continuity_path),
                      'outputMode': 'AudioWorklet', 'routeOverride': False,
                      'seconds': audio['seconds'], 'sampleRate': audio['sampleRate'], 'channels': audio['channels'],
                      'peak': audio['peak'], 'rms': audio['rms'], 'silence': audio['silence'],
                      'relativeSilence': audio['relativeSilence'], 'pressureEvents': len(pressure),
                      'maximumPressureMs': max(item['duration'] for item in pressure),
                      'wav': wav_path.relative_to(ROOT).as_posix(), 'wavSha256': audio['wavSha256']}
        # Keep diagnostic baselines/probes in their original identity. A failed
        # historical probe remains useful evidence and is not a current pass.
        for label in ['baseline-demo1', 'worklet-probe']:
            path = OUT / 'continuity' / f'{label}.json'
            if not path.exists():
                continue
            historical = read(path)
            assert historical['label'] == label
            assert historical['routeOverride'] is (label == 'worklet-probe')
            item = {'label': label, 'version': historical['version'], 'routeOverride': historical['routeOverride'],
                    'frontendSha256': historical['frontendSha256'], 'report': path.relative_to(ROOT).as_posix(),
                    'reportSha256': digest(path), 'scope': 'Historical diagnostic recording, not a rerun of this release',
                    'failure': historical.get('failure'), 'silence': historical.get('silence'),
                    'relativeSilence': historical.get('relativeSilence')}
            if historical.get('wavSha256'):
                wav = path.with_suffix('.wav')
                assert historical['wavSha256'] == digest(wav)
                item.update(wav=wav.relative_to(ROOT).as_posix(), wavSha256=historical['wavSha256'])
            comparisons.append(item)
    result = {'version': version, 'verifiedAt': datetime.now(timezone.utc).isoformat(),
              'scope': ('Compact score UI and measured continuous-fixture playback under UI pressure; historical whole-library transcription checks were not rerun.'
                        if args.playback_details else 'Demo labeling and whole-song UI defaults; historical music-engine corpus checks were not rerun.'),
              'packageMatchesWorkspace': True, 'verifiedFiles': len(files),
              'frontendSha256': gui['frontendSha256'], 'desktopChecks': gui['checks'],
              'files': len(gui['files']), 'sourcePdfsUnchanged': True,
              'embeddedWorkerModulesMatchSource': worker['modules'], 'workerMatchesBuild': True,
              'engineFilesUnchanged': len(recorded_engine) - len(changed_engine),
              'allowedChangedFiles': sorted(changed_engine), 'engineManifestSha256': digest(engine_path),
              'desktopReportSha256': digest(gui_path),
              'inheritedRecognitionEvidence': {'version': previous['version'], 'scope': previous['scope'],
                  'report': previous_path.relative_to(ROOT).as_posix(), 'sha256': digest(previous_path),
                  'files': previous['files'], 'measures': previous['measures'],
                  'audiblePassages': previous['audiblePassages'], 'estimatedBars': previous['estimatedBars'],
                  'rerunForThisUiRelease': False}}
    if args.playback_details:
        result.update(layout=gui['viewports'], continuity=continuity, playerControls=player_controls,
                      existingUserCache=user_cache,
                      historicalComparisonEvidence=comparisons, recognitionAndMidiModelCodeUnchanged=True)
    result_path = OUT / ('playback-details-verification.json' if args.playback_details else 'ui-release-verification.json')
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0)

if args.playback_corpus:
    report = read(OUT / 'playback-corpus/report.json')
    assert report['version'] == version and report['packaged']
    assert report['workerSha256'] == worker['workerSha256']
    assert report['frontendSha256'] == digest(APP / 'dist/index.html')
    assert report['checks'] and all(report['checks'].values()) and not report['consoleErrors']
    original = read(ROOT / 'research/pdf_audit.json')
    expected = {Path(item['source']).name: item['sha256_before'] for item in original['files']}
    assert {r['name'] for r in report['files']} == set(expected)
    for item in report['files']:
        assert item['pass'] and item['rawRecognitionUnchangedByListening'] and item['sourceUnchanged']
        assert item['individuallyAuditionable'] == item['measures'], f"Unplayable bars remain: {item['name']}"
        assert digest(Path(item['source'])) == item['sha256'] == expected[item['name']]
        assert {1, (item['measures'] + 1) // 2, item['measures']} <= {p['start'] for p in item['passages']}
        assert all(not p.get('failure') and p['highlighted'] and (p['audible'] or p['restOnly'] and p['notes'] == 0) for p in item['passages'])
        assert any(p['audible'] for p in item['passages'])
    assert {p.name for p in Path(original['source']).glob('*.pdf')} == set(expected)
    scores = [read(p) for p in (OUT / 'playback-corpus/scores').glob('score-*.json')]
    assert len(scores) == len(expected) and all(s['recognizer'] == 'tab-omr-1.8' for s in scores)
    for score in scores:
        assert score['id'] == expected[score['fileName']]
        assert [m['index'] for m in score['measures']] == list(range(len(score['measures'])))
        assert [m['number'] for m in score['measures']] == list(range(1, len(score['measures']) + 1))
        assert len({m['id'] for m in score['measures']}) == len(score['measures'])
        for page in score['pages']:
            assert page['measureIds'] == [m['id'] for m in score['measures'] if m['page'] == page['index']]
    units = read(OUT / 'playback-corpus/unit-tests.json')
    assert units['version'] == version and units['typescript']['passed'] >= 55 and units['python']['passed'] >= 74
    assert units['typescript']['failed'] == units['python']['failed'] == 0
    assert f"# pass {units['typescript']['passed']}" in (OUT / 'playback-corpus/typescript-tests.tap').read_text(encoding='utf-8')
    assert f"Ran {units['python']['passed']} tests" in (OUT / 'playback-corpus/python-tests.txt').read_text(encoding='utf-8-sig')
    fresh = read(OUT / 'playback-corpus/fresh-import-report.json')
    assert fresh['version'] == version and fresh['workerSha256'] == worker['workerSha256']
    assert len(fresh['files']) == len(scores) and all(f['pass'] and f['sourceUnchanged'] for f in fresh['files'])
    font = read(ROOT / 'public/soundfont/meta-steel-manifest.json')
    assert {p.name for p in (APP / 'dist/soundfont').glob('*.sf[23]')} == {font['file']}
    assert digest(APP / 'dist/soundfont' / font['file']) == font['sha256']
    assert digest(ROOT / 'public/soundfont' / font['file']) == font['sha256']
    assert digest(APP / 'licenses' / font['licenseFile']) == digest(ROOT / 'public/soundfont' / font['licenseFile'])
    assert digest(APP / 'licenses/Sonivox-LICENSE.txt') == digest(ROOT / 'public/soundfont/Sonivox-LICENSE.txt')
    font_audit = read(OUT / 'guitar-audio/soundfont-audit.json')['current']
    assert font_audit['sha256'] == font['sha256'] and font_audit['guitarSampleCount'] == 375
    assert font_audit['routingCombinationsChecked'] == 97536 and font_audit['originalOggPayloadsVerified']
    assert digest(APP / 'licenses/PDF-to-GP5-MIT.txt') == digest(ROOT / 'backend/licenses/PDF-to-GP5-MIT.txt')
    audio = read(OUT / 'guitar-audio/meta-steel-1.8.json')
    previous_audio = read(OUT / 'guitar-audio/sonivox-1.5.json')
    assert not audio.get('failure')
    assert audio['audible'] and audio['rms'] > .001 and .01 < audio['peak'] < 1 and not audio['errors']
    assert audio['soundfontSha256'] == font['sha256']
    assert audio['frontendSha256'] == digest(APP / 'dist/index.html')
    assert audio['notesSha256'] == previous_audio['notesSha256']
    assert audio['wavSha256'] == digest(OUT / 'guitar-audio/meta-steel-1.8.wav')
    assert audio['program'] == 25 and any(u.endswith('/meta-steel-guitar.sf2') for u in audio['fontRequests'])
    midi_audit = read(OUT / 'raw-midi-audit.json')
    assert midi_audit['version'] == version and midi_audit['passed'] and midi_audit['scores'] == 26
    assert midi_audit['guitarAudioSourceSha256'] == digest(ROOT / 'src/guitar-audio.ts')
    assert all(row['passed'] and row['inputRecognizer'] == 'tab-omr-1.8' for row in midi_audit['rows'])
    synth_audit = read(OUT / 'guitar-audio/meta-steel-synth-audit.json')
    assert synth_audit['soundfontSha256'] == font['sha256'] and synth_audit['originalGuitarSamplesDecoded'] == 375
    assert synth_audit['samePitchDifferentStringsVerified'] and len(synth_audit['observations']) == 18
    assert digest(OUT / 'guitar-audio' / synth_audit['wavFile']) == synth_audit['wavSha256']
    supplemental = {}
    for name in ['gaps-package', 'research-package', 'alphatab-package']:
        item = read(OUT / f'{name}.json')
        assert item['version'] == version and item['packaged'] and not item.get('failure') and not item.get('error')
        assert item['checks'] and all(item['checks'].values()) and item['consoleErrors'] == []
        supplemental[name] = len(item['checks'])
        assert item['frontendSha256'] == digest(APP / 'dist/index.html')
    user = read(OUT / 'playback-corpus/user-cache-playback.json')
    assert user['version'] == version and user['existingUserCache'] and not user.get('failure')
    assert all(user['checks'].values()) and user['consoleErrors'] == []
    assert user['frontendSha256'] == digest(APP / 'dist/index.html')
    assert sorted((r['start'], r['end']) for r in user['houseRanges']) == [(1, 100), (1, 126)]
    assert all(r['audible'] and r['noEstimatedTiming'] for r in user['houseRanges'])
    assert sorted(b['bar'] for b in user['houseBars']) == [31, 52, 85, 86, 87, 88, 91, 92, 109]
    assert all(b['audible'] and b['highlighted'] and b['noEstimatedTiming'] for b in user['houseBars'])
    benchmark = read(OUT / 'recognition-benchmark.json')
    assert benchmark['summary']['fullPassagesExact'] == benchmark['summary']['fullPassages']
    assert benchmark['summary']['linkCasesExact'] == benchmark['summary']['linkCases']
    research = Path.home() / 'Desktop/识谱调音播放-研究资料-20261016'
    manifest = read(research / 'archive-manifest.json')['files']
    assert all(digest(research / item['path']) == item['sha256'] for item in manifest)
    result = {'version': version, 'verifiedAt': datetime.now(timezone.utc).isoformat(),
              'scope': report['scope'], 'packageMatchesWorkspace': True, 'verifiedFiles': len(files),
              'embeddedWorkerModulesMatchSource': worker['modules'], 'workerMatchesBuild': True,
              'unitTests': {'typescript': units['typescript']['passed'], 'python': units['python']['passed']},
              'supplementalDesktopChecks': supplemental, 'existingUserCacheAudioPassed': True,
              'files': len(scores), 'pages': sum(len(s['pages']) for s in scores),
              'measures': sum(len(s['measures']) for s in scores),
              'audiblePassages': sum(p['audible'] for r in report['files'] for p in r['passages']),
              'restOnlyPassages': sum(p['restOnly'] for r in report['files'] for p in r['passages']),
              'individuallyAuditionable': sum(r['individuallyAuditionable'] for r in report['files']),
              'estimatedBars': sum(r['estimatedBars'] for r in report['files']),
              'soundfont': {'name': font['name'], 'programs': [item['program'] for item in font['strings']], 'sampleCount': font['guitarSampleCount'], 'sha256': font['sha256']},
              'actualGuitarAudioCaptured': True,
              'sourcePdfsUnchanged': True, 'researchFilesUnchanged': len(manifest),
              'benchmark': benchmark['summary']}
    (OUT / 'playback-release-verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0)

desktop = {}
for name in (['storage-package'] if args.storage_only else ['gaps-package', 'research-package']):
    report = read(OUT / f'{name}.json')
    assert report['version'] == version and report['packaged']
    assert report['checks'] and all(report['checks'].values()) and not report.get('failure')
    assert report['consoleErrors'] == []
    desktop[name] = len(report['checks'])
if args.storage_only:
    previous_worker = read(OUT / 'baseline-1.4.0/worker-code-verification.json')
    assert worker['workerSha256'] == previous_worker['workerSha256']
    assert worker['records'] == previous_worker['records']
    recovery = read(OUT / 'storage-user-recovery.json')
    assert recovery['cacheRecovered'] and recovery['saveAndReopenPassed']
    assert recovery['pdfUnchanged'] and recovery['initialRecognitionUnchanged']
else:
    smoke = read(OUT / 'desktop-package-smoke.json')
    assert smoke['version'] == version and smoke['packagedWithoutSystemPython']
    assert smoke['consoleErrors'] == [] and all(value for value in smoke.values() if isinstance(value, bool))
    desktop['smoke'] = sum(isinstance(value, bool) for value in smoke.values())

original = read(ROOT / 'research/pdf_audit.json')
folder = Path(original['source'])
assert {p.name for p in folder.glob('*.pdf')} == {Path(item['source']).name for item in original['files']}
assert all(digest(Path(item['source'])) == item['sha256_before'] for item in original['files'])
research = Path.home() / 'Desktop/识谱调音播放-研究资料-20261016'
manifest = read(research / 'archive-manifest.json')['files']
assert all(digest(research / item['path']) == item['sha256'] for item in manifest)
corpus = read(OUT / 'audit/corpus.json')
scores = [read(path) for path in (OUT / 'audit').glob('score-*.json')]
assert len(scores) == len(corpus) == len(original['files'])
assert all(score['recognizer'] == 'tab-omr-1.4' for score in scores)
assert all(row['sourceUnchanged'] for row in corpus)
bars = [bar for score in scores for bar in score['measures']]
benchmark = read(OUT / 'recognition-benchmark.json')
assert benchmark['summary']['fullPassagesExact'] == benchmark['summary']['fullPassages']
assert benchmark['summary']['linkCasesExact'] == benchmark['summary']['linkCases']
assert benchmark['summary']['noteSequenceMatched'] == benchmark['summary']['expectedNotes'] == benchmark['summary']['actualNotes']
result = {'version': version, 'verifiedAt': datetime.now(timezone.utc).isoformat(),
          'scope': 'storage patch' if args.storage_only else 'full validation',
          'unitTests': {'typescript': 39} if args.storage_only else {'typescript': 39, 'python': 51}, 'desktopChecks': desktop,
          'backendUnchangedSince1_4_0': args.storage_only,
          'packageMatchesWorkspace': True, 'verifiedFiles': len(files), 'frozenFiles': len(frozen_files),
          'embeddedWorkerModulesMatchSource': worker['modules'], 'workerMatchesBuild': True,
          'sourcePdfsUnchanged': True, 'researchFilesUnchanged': len(manifest),
          'corpus': {'files': len(corpus), 'pages': sum(r['pages'] for r in corpus), 'measures': len(bars),
                     'ruleReady': sum(r['ready'] for r in corpus),
                     'multiscaleChecked': sum(bool(m.get('scaleCheck')) for m in bars),
                     'multiscaleDisagreements': sum(m.get('scaleCheck', {}).get('agreement') is False for m in bars)},
          'benchmark': benchmark['summary'], 'baselineBenchmark': benchmark['baseline']['summary']}
(OUT / ('storage-release-verification.json' if args.storage_only else 'gaps-release-verification.json')).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
print(json.dumps(result, ensure_ascii=False))
