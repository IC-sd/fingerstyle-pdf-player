"""Verify the safety/recognition/pause release against its shipped bytes.

Historical reports keep their original meaning. Every runtime report used here
must identify this release; annotated passages are recomputed from fresh scores.
"""
from datetime import datetime, timezone
from pathlib import Path
from array import array
import hashlib
import importlib.metadata
import json
import marshal
import math
import re
import sys
import types
import wave

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'release/弦间/resources/app'
OUT = ROOT / 'test-results'
RESULT = OUT / 'safety-update/release-verification.json'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def true_checks(report, required, label):
    checks = report['checks']
    check(set(required) <= set(checks), f'{label}: missing checks {set(required) - set(checks)}')
    check(all(checks[name] is True for name in required), f'{label}: required check failed')
    check(all(value is True for value in checks.values()), f'{label}: failed/invalid check')


def same_release(report, label, *, packaged=True, errors='consoleErrors'):
    check(report['version'] == VERSION, f'{label}: stale version')
    if packaged:
        check(report['packaged'] is True, f'{label}: must use delivered desktop app')
    check(report['frontendSha256'] == FRONTEND, f'{label}: stale frontend')
    check(report['workerSha256'] == WORKER, f'{label}: stale frozen worker')
    check(report[errors] == [], f'{label}: runtime errors')
    check(not report.get('failure') and not report.get('error'), f'{label}: incomplete run')


def source_tree(folder):
    return {p.relative_to(folder).as_posix(): p for p in folder.rglob('*')
            if p.is_file() and '__pycache__' not in p.parts}


def verify_package():
    files = []
    for name in ('src', 'backend', 'electron', 'scripts', 'docs', 'dist'):
        sources = source_tree(ROOT / name)
        delivered = source_tree(APP / name)
        # The frozen runtime is intentionally additional to backend sources.
        if name == 'backend':
            delivered = {key: value for key, value in delivered.items() if not key.startswith('recognizer/')}
        check(set(sources) == set(delivered), f'Package inventory differs: {name}')
        files.extend(sources.values())
    files += [ROOT / name for name in ('package.json', 'package-lock.json', 'README.md', 'THIRD_PARTY.md',
                                      'requirements.txt', 'vite.config.ts', 'tsconfig.json', 'index.html')]
    for source in files:
        check(digest(source) == digest(APP / source.relative_to(ROOT)), f'Stale packaged file: {source}')
    check(read(APP / 'package.json')['version'] == VERSION, 'Packaged version differs')
    lock = read(ROOT / 'package-lock.json')
    check(lock['version'] == lock['packages']['']['version'] == VERSION, 'Lockfile version differs')

    worker = read(OUT / 'worker-code-verification.json')
    check(worker['version'] == VERSION and worker['allMatch'] is True, 'Stale worker verification')
    modules = {p.name: p for p in (ROOT / 'backend').glob('*.py')}
    check(worker['modules'] == len(worker['records']) == len(modules) == 19, 'Incomplete frozen module coverage')
    check({r['source'] for r in worker['records']} == set(modules), 'Worker report module inventory differs')
    for row in worker['records']:
        check(row['bytecodeMatches'] is True and digest(modules[row['source']]) == row['sha256'],
              f'Stale worker source: {row["source"]}')
    frozen = ROOT / '.cache/frozen/recognizer'
    sources, delivered = source_tree(frozen), source_tree(APP / 'backend/recognizer')
    check(sources and set(sources) == set(delivered), 'Frozen runtime inventory differs')
    for name, source in sources.items():
        check(digest(source) == digest(delivered[name]), f'Frozen runtime differs: {name}')
    check(digest(frozen / 'recognizer.exe') == WORKER == worker['workerSha256'], 'Worker binary differs')

    # Independently inspect embedded bytecode, rather than trusting a JSON flag.
    sys.path.insert(0, str(ROOT / '.cache/build-python'))
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(frozen / 'recognizer.exe'))
    embedded = archive.open_embedded_archive('PYZ.pyz')

    def normalize(code):
        return code.replace(co_filename='<source>', co_consts=tuple(
            normalize(value) if isinstance(value, types.CodeType) else value for value in code.co_consts))

    for name, source in modules.items():
        stored = marshal.loads(archive.extract('entry')) if source.stem == 'entry' else embedded.extract(source.stem)
        current = compile(source.read_bytes(), str(source), 'exec', dont_inherit=True, optimize=0)
        check(normalize(stored) == normalize(current), f'Embedded bytecode differs: {name}')
    return {'verifiedFiles': len(files), 'frozenFiles': len(sources), 'embeddedWorkerModulesMatchSource': len(modules)}


def verify_soundfont():
    font = read(ROOT / 'public/soundfont/meta-steel-manifest.json')
    check(font['sha256'] == BANK and font['guitarSampleCount'] == 375, 'Steel guitar bank changed')
    check(font['license'] == 'CC0-1.0' and len(font['strings']) == 6, 'Incomplete guitar provenance')
    check({p.name for p in (APP / 'dist/soundfont').glob('*.sf[23]')} == {font['file']}, 'Unexpected playback bank')
    for base in (ROOT / 'public/soundfont', APP / 'dist/soundfont'):
        file = base / font['file']
        check(file.stat().st_size == font['bytes'] and digest(file) == BANK, 'Guitar bank bytes differ')
    licenses = {
        font['licenseFile']: ROOT / 'public/soundfont' / font['licenseFile'],
        'Sonivox-LICENSE.txt': ROOT / 'public/soundfont/Sonivox-LICENSE.txt',
        'PDF-to-GP5-MIT.txt': ROOT / 'backend/licenses/PDF-to-GP5-MIT.txt',
        'alphaTab-MPL-2.0.txt': ROOT / 'node_modules/@coderline/alphatab/LICENSE',
    }
    distribution = importlib.metadata.distribution('PyMuPDF')
    licenses['PyMuPDF-AGPL.txt'] = Path(distribution.locate_file(next(
        file for file in distribution.files if str(file).endswith('/COPYING'))))
    for name, source in licenses.items():
        check(digest(APP / 'licenses' / name) == digest(source), f'License differs: {name}')
    for name in ('alphaTab-worklet-source.txt', 'alphaTab-pause-source.txt'):
        check((APP / 'backend/licenses' / name).stat().st_size > 1000, f'MPL source missing: {name}')
    return {'sha256': BANK, 'samples': font['guitarSampleCount'], 'licenses': sorted(licenses)}


def verify_inputs():
    audit = read(ROOT / 'research/pdf_audit.json')
    expected = {Path(row['source']).name: row['sha256_before'] for row in audit['files']}
    check(len(expected) == len(audit['files']) == 26, 'Incomplete PDF baseline')
    check({p.name for p in Path(audit['source']).glob('*.pdf')} == set(expected), 'PDF corpus inventory changed')
    for row in audit['files']:
        check(digest(Path(row['source'])) == row['sha256_before'], f'Original PDF changed: {row["source"]}')
    research = Path.home() / 'Desktop/识谱调音播放-研究资料-20261016'
    manifest = read(research / 'archive-manifest.json')['files']
    check(len(manifest) == len({r['path'] for r in manifest}) == 442, 'Incomplete research baseline')
    for row in manifest:
        file = (research / row['path']).resolve()
        check(file.is_relative_to(research.resolve()), 'Invalid research manifest path')
        check(file.stat().st_size == row['bytes'] and digest(file) == row['sha256'], f'Research file changed: {file}')
    return expected


def verify_units():
    report = read(OUT / 'playback-corpus/unit-tests.json')
    check(report['version'] == VERSION, 'Stale unit test version')
    expected = {p.relative_to(ROOT).as_posix() for folder in ('backend', 'src', 'electron', 'tests')
                for p in (ROOT / folder).rglob('*') if p.is_file() and p.suffix in ('.py', '.ts', '.vue', '.cjs', '.mjs', '.json')}
    expected.update(('scripts/alphatab-worklet-patch.mjs', 'vite.config.ts',
                     'backend/licenses/alphaTab-worklet-source.txt', 'backend/licenses/alphaTab-pause-source.txt'))
    hashes = {name.replace('\\', '/'): sha for name, sha in report['sourceHashes'].items()}
    check(len(hashes) == len(report['sourceHashes']) and set(hashes) == expected, 'Incomplete unit source coverage')
    for name, sha in hashes.items():
        check(digest(ROOT / name) == sha, f'Unit report refers to older source: {name}')
    ts, py = report['typescript'], report['python']
    check(ts['failed'] == py['failed'] == 0 and ts['passed'] >= 64 and py['passed'] >= 84, 'Incomplete regression suites')
    tap = (OUT / 'playback-corpus/typescript-tests.tap').read_text(encoding='utf-8-sig')
    python = (OUT / 'playback-corpus/python-tests.txt').read_text(encoding='utf-8-sig')
    check(re.search(rf'^# pass {ts["passed"]}$', tap, re.M) is not None and '# fail 0' in tap, 'TypeScript log/count differs')
    check(f'Ran {py["passed"]} tests' in python and re.search(r'^OK\s*$', python, re.M), 'Python log/count differs')
    for name in ('recognition merges only requested drafts', 'storage revision is not an editable history field',
                 'secondary Electron instances quit before library initialization'):
        check(name in tap, f'Regression omitted from executed suite: {name}')
    return {'typescript': ts['passed'], 'python': py['passed'], 'sourceFiles': len(hashes)}


def verify_corpus(expected):
    fresh = read(OUT / 'playback-corpus/fresh-import-report.json')
    check(fresh['version'] == VERSION and fresh['workerSha256'] == WORKER, 'Stale fresh imports')
    check(len(fresh['files']) == 26 and {f['name'] for f in fresh['files']} == set(expected), 'Incomplete fresh import inventory')
    check(read(OUT / 'playback-corpus/current-run.json')['library'] == fresh['library'], 'Corpus library pointer differs')
    library = Path(fresh['library'])
    for row in fresh['files']:
        check(row['pass'] is True and row['sourceUnchanged'] is True and row['sha256'] == expected[row['name']],
              f'Fresh import failed: {row["name"]}')
        check(not row.get('failure'), f'Incomplete fresh import: {row["name"]}')
    paths = sorted((OUT / 'playback-corpus/scores').glob('score-*.json'))
    check(len(paths) == 26, 'Incomplete score export inventory')
    scores = [read(path) for path in paths]
    check({s['fileName'] for s in scores} == set(expected), 'Score filenames differ')
    for score in scores:
        check(score['recognizer'] == RECOGNIZER and score['id'] == expected[score['fileName']], 'Stale score recognition')
        check(score['storageRevision'] == 1, 'Corpus export contains an edited save')
        check(read(library / f'{score["id"]}.json') == score, 'Export differs from fresh library snapshot')
        check(read(library / f'{score["id"]}.recognition.json') == {k: v for k, v in score.items() if k != 'storageRevision'},
              'Immutable recognition snapshot differs from fresh corpus')
        check([m['index'] for m in score['measures']] == list(range(len(score['measures']))), 'Noncontiguous measure indices')
        check([m['number'] for m in score['measures']] == list(range(1, len(score['measures']) + 1)), 'Noncontiguous measure numbers')
        check(all(p['measureIds'] == [m['id'] for m in score['measures'] if m['page'] == p['index']] for p in score['pages']),
              'Page measure mapping differs')
    play = read(OUT / 'playback-corpus/report.json')
    same_release(play, 'corpus playback')
    check(play['workerSha256'] == WORKER and play['library'] == fresh['library'], 'Playback did not use fresh worker/library')
    check(len(play['files']) == 26 and {r['name'] for r in play['files']} == set(expected), 'Incomplete playback corpus')
    true_checks(play, ('frozenWorkerWithoutSystemPython', 'allSelectedFilesPass', 'originalFilesUnchanged', 'noRendererErrors'), 'corpus playback')
    lookup = {s['fileName']: s for s in scores}
    for row in play['files']:
        check(row['pass'] is True and row['sourceUnchanged'] is True and row['rawRecognitionUnchangedByListening'] is True,
              f'Playback failed or modified recognition: {row["name"]}')
        check(row['sha256'] == expected[row['name']] and row['measures'] == len(lookup[row['name']]['measures']), 'Playback score differs')
        check(row['individuallyAuditionable'] == row['measures'], 'Unplayable recognized measure')
        check(row['initialRange'] == [0, row['measures'] - 1], 'Initial selection must be the whole song')
        check({1, (row['measures'] + 1) // 2, row['measures']} <= {p['start'] for p in row['passages']}, 'Missing first/middle/last audio')
        check(all(p['highlighted'] is True and (p['audible'] is True or p['restOnly'] is True) and not p.get('failure')
                  for p in row['passages']), 'Failed playback passage')
    passages = sum(len(row['passages']) for row in play['files'])
    check(passages >= 98, 'Playback corpus must cover at least the prior 98 passages')
    return scores, play, passages


def verify_references(scores, expected):
    sys.path.insert(0, str(ROOT / 'scripts'))
    from benchmark_scores import evaluate
    folder = OUT / 'playback-corpus/scores'
    fixture = read(ROOT / 'tests/fixtures/user-score-reference.json')
    check(len(fixture['cases']) == 33 and len(fixture['linkCases']) == 3, 'Fixed reference inventory changed')
    for row in [*fixture['cases'], *fixture['linkCases']]:
        check(row['sourceSha256'] == expected[row['fileName']], 'Reference source changed')
    benchmark = evaluate(folder, fixture['cases'], fixture['linkCases'])
    check(all(r['notesExact'] is True and r['rhythmExact'] is not False for r in benchmark['records']), 'Existing 33-passage benchmark regressed')
    check(all(r['matches'] is True for r in benchmark['links']), 'Existing tie benchmark regressed')
    manual = read(OUT / 'overall-audit-2026-10-24/pdf-review/manual-reference.json')
    # File identities come from the audit's original baseline, never from its old predictions.
    old = {r['score']: r['fileName'] for r in read(OUT / 'overall-audit-2026-10-24/pdf-review/result.json')['records']}
    lookup = {s['fileName']: s for s in scores}
    check(len(manual['cases']) == 8 and len({c['score'] for c in manual['cases']}) == 4, 'Audit reference inventory changed')
    records = []
    sort_group = lambda values: sorted(values, key=lambda note: (note[0], str(note[1])))
    for case in manual['cases']:
        score = lookup[old[case['score']]]
        bar = score['measures'][case['measure'] - 1]
        groups = []
        harmonics = []
        for beat in bar['beats']:
            notes = [n for n in beat['notes'] if not (case['mode'] == 'printed-notes' and n.get('tie'))]
            group = sort_group([[n['string'], 'x' if n.get('raw', '').lower() == 'x' else n['fret']] for n in notes])
            if group or case['mode'] != 'printed-notes':
                groups.append(group)
            for note in notes:
                if note.get('harmonic'):
                    harmonic = note['harmonic']
                    physical_touch = harmonic['touch'] + (note['fret'] if harmonic['type'] == 'artificial' else 0)
                    harmonics.append([note['string'], note['fret'], physical_touch])
        durations = [round(b['duration'], 6) for b in bar['beats']]
        notes_ok = groups == [sort_group(group) for group in case['groups']]
        rhythm_ok = durations == case['durations'] if 'durations' in case else None
        harmonic_ok = sorted(harmonics) == sorted(case['harmonics']) if 'harmonics' in case else None
        row = {'fileName': score['fileName'], 'measure': case['measure'], 'mode': case['mode'],
               'notesExact': notes_ok, 'rhythmExact': rhythm_ok, 'harmonicsExact': harmonic_ok,
               'actualGroups': groups, 'actualDurations': durations, 'actualHarmonics': harmonics}
        check(notes_ok and rhythm_ok is not False and harmonic_ok is not False,
              f'Audit reference still fails: {score["fileName"]} bar {case["measure"]}: {row}')
        records.append(row)
    return benchmark['summary'], {'scope': manual['scope'], 'records': records, 'passages': 8, 'allMatch': True}


DESKTOP_CHECKS = {
    'features-package': ('continuousDragBothDirections', 'multivoiceAudioAndUndoRedo', 'historySurvivesRestartAndRestoresBaseline', 'dcFineAudioReturnsAndStops', 'dsCodaAudioAndMissingTargetGate'),
    'gaps-package': ('actualCrossStaffAndPageTies', 'crossStaffDestinationAlonePlaysAndHighlights', 'crossPageDestinationAlonePlaysAndHighlights', 'romanCapoSuggestionRequiresConfirmation', 'actualHarmonicCandidatesVisibleAndReviewRetained', 'manualConfirmationClearsScaleConflictAndPersists', 'confirmedImageDraftProducesAudio', 'rerecognitionPreservesConfirmedEdits', 'actualGraceAndTempoRecoveredWithoutAutoConfirming'),
    'research-package': ('vectorEvidenceVisible', 'specialTuningNeedsConfirmation', 'manualTuningEvidenceSaved', 'libraryCountExcludesAmbiguity', 'unresolvedDigitsRemainVisibleDuringPlayback', 'correctionClearsUncertainty', 'evidenceSurvivesRestartUndoRedo', 'studyPdfMissingRhythmRequiresEstimatedDraftConsent'),
    'alphatab-package': ('stopWhileWorkletModulePending', 'digitalSeekWhilePaused', 'digitalSeekWhilePlaying', 'repeatOccurrenceKeepsPdfRange', 'countInUsesFixedTempo', 'countInSurvivesTempoModeReload', 'resumeAndStopDuringCountIn', 'countInUsesMeter', 'countInCanBeDisabled'),
    'storage-package': ('actualSameDirectoryExdev', 'realPdfImportedOnAffectedFilesystem', 'manualCorrectionSavedAndAudioPlays', 'restartUndoRedoKeepsCorrections', 'interruptedCacheRecoveredWithDamagedBytesPreserved', 'failedFirstImportRecoveredInPackagedApp', 'switchedPdfCanvasBelongsToRecoveredScore', 'originalPdfAndUserRecognitionUnchanged'),
    'compact-score-package': ('versionMarkedDemo', 'wholeSongDefaultsOnFourScores', 'compactAt1440And1200', 'nativeAudioAndHighlight', 'speedPauseStop', 'manualRangePreservedAcrossViews', 'resetWholeSong', 'panelsAndCorrectionControlsAccessible', 'sourceAndCacheUnchanged', 'noRendererErrors'),
}


def verify_desktop(scores):
    desktop = {}
    for name, required in DESKTOP_CHECKS.items():
        report = read(OUT / f'{name}.json')
        same_release(report, name)
        true_checks(report, required, name)
        desktop[name] = len(report['checks'])
        if name == 'alphatab-package':
            check(report['workletLoadDelayMs'] == 600, 'Missing delayed Worklet startup pressure')
        if name == 'storage-package':
            check(report['checks']['actualSameDirectoryExdev'] is True, 'Storage test must reproduce affected filesystem')
        if name == 'compact-score-package':
            check(len(report['files']) == 4 and len(report['viewports']) == 2, 'Incomplete score layout coverage')
            check({v['viewport']['width'] for v in report['viewports']} == {1200, 1440}, 'Missing viewport')
            for view in report['viewports']:
                viewport, score = view['viewport'], view['score']
                check(score['y'] <= 122 and score['height'] >= viewport['height'] * .72 and score['width'] >= viewport['width'] * .94,
                      'Score does not dominate the workspace')
                check(view['footer']['height'] <= 86 and view['controlsInside'] is True, 'Overflowing transport controls')
            check(all(f['start'] == 1 and f['end'] == f['measures'] for f in report['files']), 'Partial initial practice range')
    smoke = read(OUT / 'desktop-package-smoke.json')
    same_release(smoke, 'desktop smoke', packaged=False)
    required = ('packagedWithoutSystemPython', 'imported', 'sourceUnchanged', 'playbackAndPdfHighlight', 'audioOutput',
                'pause', 'tempo', 'rectangleSelection', 'loop', 'pendingMeasureRequiresDraftConsent', 'digitalScore', 'saved',
                'pdfRetainedAfterTabSwitch', 'imageDraftsRequireDraftConsent', 'imageBoundaryEditAndUndo',
                'manuallyEnteredImageExercisePlays', 'imageSourceUnchanged', 'savedCorrectionRestored', 'imageCorrectionRestored',
                'realImageRecognitionAndHarmonicPlayback', 'repeatMapsToOriginalPdf', 'recognitionCancelledWithoutLosingCorrections',
                'closeSavesPendingCorrections')
    check(all(smoke[name] is True for name in required), 'Desktop smoke incomplete')
    qing = next(s for s in scores if s['fileName'].startswith('晴天'))
    check(smoke['defaultRange'] == f'1–{len(qing["measures"])}', 'Smoke did not default to the entire score')
    desktop['desktop-package-smoke'] = len(required)
    safety = read(OUT / 'safety-update/desktop.json')
    same_release(safety, 'safety desktop')
    check(safety['workerSha256'] == WORKER and safety['soundfontSha256'] == BANK and safety['sourceUnchanged'] is True, 'Safety inputs differ')
    true_checks(safety, ('modalFocusIsolation', 'cancelDiscardsStaleRecognition', 'selectionMergePreservesCorrections',
                         'staleSaveRejected', 'singleInstanceActivation'), 'safety desktop')
    details = safety['details']
    check(len(details['focusTraversal']) >= 20 and all(s['inDialog'] is True and s['underlay'] is False for s in details['focusTraversal']), 'Tab focus escaped the recognition modal')
    check(details['modalGuard'] == {'workspace': True, 'sidebar': True, 'undoCreatedDirtyEdit': False}, 'Modal keyboard guard incomplete')
    revisions = details['revisions']
    check(revisions['afterManual'] == 1 and revisions['afterMerge'] == 2 and revisions['historyEntries'] >= 2, 'Merge/save revision regression')
    stale = details['staleSave']
    check(stale['rejected'] is True and stale['message'] and stale['revision'] == 3, 'Stale save was not rejected')
    instance = details['singleInstance']
    check(instance['code'] == 0 and instance['activation'] == {'count': 1, 'events': 1, 'visible': True, 'minimized': False, 'focused': True}, 'Second instance did not activate the existing window')
    desktop['safety-update/desktop'] = len(safety['checks'])
    return desktop


def verify_audio(scores):
    midi = read(OUT / 'raw-midi-audit.json')
    check(midi['version'] == VERSION and midi['passed'] is True and midi['scores'] == 26, 'Stale/failed MIDI audit')
    check(midi['guitarAudioSourceSha256'] == digest(ROOT / 'src/guitar-audio.ts'), 'MIDI audit source differs')
    check(midi['measures'] == sum(len(s['measures']) for s in scores) and midi['groups'] == len(midi['rows']), 'Incomplete MIDI coverage')
    check({r['score'] for r in midi['rows']} == set(range(1, 27)), 'Missing MIDI score')
    inputs = {p.name: digest(p) for p in (OUT / 'playback-corpus/scores').glob('score-*.json')}
    check(midi['inputScoreHashes'] == inputs, 'MIDI audit refers to an earlier score snapshot')
    for row in midi['rows']:
        check(row['inputRecognizer'] == RECOGNIZER and all(row[name] is True for name in (
            'identicalAttacks', 'identicalPitchCurves', 'identicalTickShift', 'identicalScoreEnd', 'sourceUnmodified', 'passed')), 'MIDI routing regression')
    for index, score in enumerate(scores, 1):
        covered = [number for row in midi['rows'] if row['score'] == index
                   for number in range(row['start'], row['start'] + row['count'])]
        check(covered == list(range(1, len(score['measures']) + 1)), f'MIDI group coverage differs: score {index}')
    pause = read(OUT / 'pause-fix/latest.json')
    same_release(pause, 'pause playback')
    check(pause['workerSha256'] == WORKER and pause['soundfontSha256'] == BANK, 'Pause binaries differ')
    check(pause['errors'] == [] and pause['worklets'] > 0 and pause['sourceUnchanged'] is True, 'Pause route/errors invalid')
    check(pause['sourceHash'] in PDFS.values(), 'Pause PDF is outside the validated corpus')
    for key in ('precisePauseAndResume', 'sustainedNoteRecoversBeforeNextAttack', 'pauseDuringCountIn'):
        check(pause['checks'][key] is True, f'Pause check incomplete: {key}')
    check(len(pause['trials']) >= 3, 'Insufficient precise pause trials')
    for trial in pause['trials']:
        before, paused, resumed = trial['before'], trial['paused'], trial['resumedFirstPosition']
        check(paused['currentTime'] >= before['currentTime'] - 5 and paused['currentTime'] >= 1000, 'Pause clock snapped backwards')
        check(abs(resumed['currentTime'] - paused['currentTime']) < 20, 'Resume clock skipped/replayed audio')
        check(trial['resumedNotes'] and all(n['tick'] >= paused['currentTick'] for n in trial['resumedNotes']), 'Resume replayed old notes')
    sustain = pause['sustain']
    check(sustain['before'] > 1e-5 and sustain['paused'] < 1e-6 and sustain['resumed'] > 1e-5, 'Sustained note did not recover audibly')
    check(sustain['resumedPosition']['currentTime'] < 2500, 'Sustain test reached the next attack')
    for name, expected in (('countIn4of4', 4000), ('countIn3of4', 3000)):
        count = pause['checks'][name]
        check(count['expectedMs'] == expected and expected * .8 <= count['elapsedMs'] < expected + 1800 and count['rms'] > 1e-6, 'Incorrect/silent count-in')

    audio = read(OUT / f'continuity/{VERSION}.json')
    same_release(audio, 'continuous PCM', errors='errors')
    check(audio['label'] == VERSION and audio['routeOverride'] is False, 'PCM test changed the shipped route')
    entries = list((APP / 'dist/assets').glob('index-*.js'))
    check(len(entries) == 1 and audio['entrySha256'] == digest(entries[0]), 'PCM entry bundle differs')
    check(audio['shippedFilesUnchanged'] is True and audio['sourcePdfUnchanged'] is True, 'PCM test altered protected files')
    check(audio['callbackCount'] == 0 and audio['metrics']['worklets'] and all(w['state'] == 'ready' for w in audio['metrics']['worklets']), 'PCM test did not use native Worklet')
    check(len(audio['metrics']['pressure']) >= 10 and all(p['duration'] >= 175 for p in audio['metrics']['pressure']), 'Missing sustained main-thread pressure')
    check(audio['seconds'] >= 11 and audio['rms'] > .001 and audio['highlighted'] is True, 'Missing actual continuous audio/highlight')
    check(all(audio[name]['worstLowRmsMs'] < 30 and audio[name]['runs'] == [] for name in ('silence', 'relativeSilence')), 'PCM contains an interruption')
    wav = OUT / f'continuity/{VERSION}.wav'
    check(digest(wav) == audio['wavSha256'], 'PCM WAV hash differs')
    with wave.open(str(wav), 'rb') as stream:
        check(stream.getframerate() == audio['sampleRate'] and stream.getnchannels() == audio['channels'] and stream.getsampwidth() == 2,
              'PCM WAV metadata differs')
        check(abs(stream.getnframes() / stream.getframerate() - audio['seconds']) < .001, 'PCM duration differs')
        pcm = array('h', stream.readframes(stream.getnframes()))
        if sys.byteorder != 'little':
            pcm.byteswap()
        bin_samples = round(stream.getframerate() * .01) * stream.getnchannels()
    # Recompute the dropout check from the delivered WAV, independently of the
    # browser's report; permit only the tiny float-to-int16 quantization error.
    rms = math.sqrt(sum(value * value for value in pcm) / len(pcm)) / 32767
    check(abs(rms - audio['rms']) < 1e-4 and rms > .001, 'WAV does not contain the reported audio energy')
    bins = [math.sqrt(sum(value * value for value in pcm[start:start + bin_samples]) /
                      len(pcm[start:start + bin_samples])) / 32767 for start in range(0, len(pcm), bin_samples)]
    wav_gaps = {}
    for name, threshold in (('silence', 1e-5), ('relativeSilence', max(1e-5, max(bins) * .001))):
        worst = run = 0
        for value in bins[100:-10]:
            run = run + 1 if value < threshold else 0
            worst = max(worst, run)
        check(worst * 10 < 30, f'WAV has an actual {name} interruption of {worst * 10} ms')
        wav_gaps[name] = {'worstLowRmsMs': worst * 10, 'threshold': threshold}
    return {'midiGroups': midi['groups'], 'attacks': midi['attacks'], 'pauseTrials': len(pause['trials']),
            'sustain': sustain, 'wavRecomputed': wav_gaps,
            'continuity': {k: audio[k] for k in ('seconds', 'wavSha256', 'silence', 'relativeSilence')}}



def configure(expected_version, expected_recognizer, result_path):
    """Import helpers without relabelling or deleting a historical receipt."""
    global VERSION, RECOGNIZER, FRONTEND, WORKER, BANK, PDFS, RESULT
    VERSION = read(ROOT / 'package.json')['version']
    RECOGNIZER = re.search(r'^VERSION = "([^"]+)"', (ROOT / 'backend/recognizer.py').read_text(encoding='utf-8'), re.M).group(1)
    check(VERSION == expected_version and RECOGNIZER == expected_recognizer,
          f'This verifier covers {expected_version} / {expected_recognizer}')
    FRONTEND = digest(APP / 'dist/index.html')
    WORKER = digest(APP / 'backend/recognizer/recognizer.exe')
    BANK = 'dc652ff35dcfffce61512ef90525018d6a6fc018ceb55c8f3d8569f3dcbe474e'
    PDFS = {}
    RESULT = result_path


def main():
    global PDFS
    configure('0.1.0-demo.4', 'tab-omr-1.10', OUT / 'safety-update/release-verification.json')
    # Remove an obsolete success record before validating, so a failed rerun cannot
    # leave an earlier green release receipt in the canonical location.
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.unlink(missing_ok=True)
    package = verify_package()
    font = verify_soundfont()
    PDFS = verify_inputs()
    units = verify_units()
    scores, playback, passages = verify_corpus(PDFS)
    benchmark, manual = verify_references(scores, PDFS)
    desktop = verify_desktop(scores)
    audio = verify_audio(scores)
    result = {'version': VERSION, 'recognizer': RECOGNIZER, 'verifiedAt': datetime.now(timezone.utc).isoformat(),
              'scope': 'Safety fixes and annotated recognition regressions; fresh corpus playback is not unknown-score transcription accuracy.',
              'packageMatchesWorkspace': True, 'workerMatchesBuild': True, 'frontendSha256': FRONTEND, 'workerSha256': WORKER,
              **package, 'soundfont': font, 'unitTests': units, 'files': len(scores), 'pages': sum(len(s['pages']) for s in scores),
              'measures': sum(len(s['measures']) for s in scores), 'passages': passages,
              'audiblePassages': sum(p['audible'] for row in playback['files'] for p in row['passages']),
              'estimatedBars': sum(row['estimatedBars'] for row in playback['files']),
              'benchmark': benchmark, 'auditReference': manual, 'desktopChecks': desktop, 'audio': audio,
              'sourcePdfsUnchanged': True, 'researchFilesUnchanged': 442}
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
