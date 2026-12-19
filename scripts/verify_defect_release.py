"""Bind demo.5 defect fixes to the actual worker, frontend, samples and PCM."""
from datetime import datetime, timezone
from pathlib import Path
import math
import json
import sys

import verify_safety_release as base

ROOT, OUT, APP = base.ROOT, base.OUT, base.APP
FIXES = OUT / 'defect-fixes-2026-11-01'


def verify_new_references(scores):
    reference_path = OUT / 'overall-audit-2026-10-29/recognition/manual-reference.json'
    fixture = base.read(reference_path)
    cases = fixture['cases']
    base.check(len(cases) == len({(c['fileName'], c['measure']) for c in cases}) == 6,
               'New audit reference inventory changed')
    base.check(len({c['fileName'] for c in cases}) == 3, 'New reference score inventory changed')
    lookup = {score['fileName']: score for score in scores}
    order = lambda group: sorted(group, key=lambda note: (note[0], str(note[1])))
    records = []
    for case in cases:
        base.check(case['sourceSha256'] == base.PDFS[case['fileName']], 'New reference PDF changed')
        bar = lookup[case['fileName']]['measures'][case['measure'] - 1]
        groups = [order([[note['string'], note['fret']] for note in beat['notes']]) for beat in bar['beats']]
        durations = [round(beat['duration'], 6) for beat in bar['beats']]
        harmonics = [[note['string'], note['fret'], note['harmonic']['touch'] +
                      (note['fret'] if note['harmonic']['type'] == 'artificial' else 0)]
                     for beat in bar['beats'] for note in beat['notes'] if note.get('harmonic')]
        row = {'fileName': case['fileName'], 'measure': case['measure'],
               'notesExact': groups == [order(group) for group in case['groups']],
               'rhythmExact': durations == case['durations'],
               'harmonicsExact': sorted(harmonics) == sorted(case['harmonics']) if 'harmonics' in case else None,
               'actualGroups': groups, 'actualDurations': durations, 'actualHarmonics': harmonics}
        base.check(row['notesExact'] and row['rhythmExact'] and row['harmonicsExact'] is not False,
                   f'New audit reference still fails: {case["fileName"]} bar {case["measure"]}: {row}')
        base.check(bar['confirmed'] is False, 'Recognition must not auto-confirm a source measure')
        records.append(row)
    expected_notes = sum(len(group) for case in cases for group in case['groups'])
    actual_notes = sum(len(group) for row in records for group in row['actualGroups'])
    base.check(expected_notes == actual_notes == 49, 'New reference note inventory differs')
    luvsic = next(score for score in scores if 'Luvsic' in score['fileName'])['measures'][1]
    base.check(luvsic['status'] == 'review', 'Optical pitch candidates must remain drafts')
    base.check(order([[n['string'], n['fret']] for n in luvsic['beats'][1]['notes']]) == [[5, 7]],
               'A clipped stem is still an extra string-six fret-one attack')
    farewell = next(score for score in scores if '诀别书' in score['fileName'])['measures'][9]
    base.check(farewell['status'] == 'review', 'Outline recognition must still require review')
    base.check(not any('人工泛音触点未恢复' in issue for issue in farewell['issues']), 'False local AH warning remains')
    base.check(not any(item.get('category') == 'harmonic' for item in farewell.get('unresolved', [])), 'Valid AH is still unresolved')
    base.check('谱面音乐符号以轮廓保存，节奏与技巧需对照确认' in farewell['issues'], 'Real outline uncertainty was removed')
    broken = next(s for s in scores if 'Mr. Broken Heart' in s['fileName'])['measures'][8]
    base.check(order([[n['string'], n['fret']] for n in broken['beats'][7]['notes']]) == [[1, 3], [3, 0]],
               'Wide ambiguous glyph became an additional pitched note')
    base.check(any(u.get('string') == 4 and u['raw'] == '6' and u.get('bbox') for u in broken['unresolved'])
               and broken['confirmed'] is False, 'Ambiguous mark lost its location or was auto-confirmed')
    return {'scope': fixture['method'], 'referenceSha256': base.digest(reference_path),
            'scores': 3, 'passages': 6, 'expectedNotes': expected_notes,
            'actualNotes': actual_notes, 'allMatch': True, 'records': records,
            'falseFretRemoved': True, 'falseHarmonicWarningRemoved': True,
            'wideAmbiguousMarkRetainedWithoutAttack': True, 'draftReviewPreserved': True}


def verify_dependencies():
    report = base.read(FIXES / 'npm-audit.json')
    snapshot = base.read(FIXES / 'dependency-snapshot.json')
    base.check(snapshot['version'] == base.VERSION and snapshot['packageLockSha256'] == base.digest(ROOT / 'package-lock.json'),
               'Dependency report refers to a different release/lockfile')
    base.check(snapshot['productionOnly'] is True and snapshot['exitCode'] == 0, 'Production audit did not complete cleanly')
    base.check(report['auditReportVersion'] == 2, 'Unexpected npm audit report')
    vulnerabilities = report['metadata']['vulnerabilities']
    base.check(vulnerabilities['high'] == vulnerabilities['critical'] == 0, 'Unresolved high/critical production advisory')
    expected = '6.2.108'
    package = base.read(ROOT / 'package.json')
    lock = base.read(ROOT / 'package-lock.json')
    installed = base.read(ROOT / 'node_modules/pdfjs-dist/package.json')['version']
    base.check(package['dependencies']['pdfjs-dist'] == lock['packages']['node_modules/pdfjs-dist']['version'] ==
               installed == snapshot['installedPdfjsVersion'] == expected, 'PDF.js version is not pinned to the reviewed patch')
    workers = list((APP / 'dist/assets').glob('pdf.worker*.mjs'))
    entries = list((APP / 'dist/assets').glob('index-*.js'))
    base.check(len(workers) == len(entries) == 1, 'Missing/duplicate bundled PDF.js entry/worker')
    for name in (workers[0], entries[0]):
        base.check(expected in name.read_text(encoding='utf8'), f'Bundled PDF.js version is stale: {name.name}')
    return {'pdfjsVersion': installed, 'packageLockSha256': snapshot['packageLockSha256'],
            'productionOnly': True, 'high': 0, 'critical': 0, 'auditSha256': base.digest(FIXES / 'npm-audit.json')}


def verify_speed():
    report = base.read(FIXES / 'speed-continuity-desktop.json')
    base.same_release(report, 'live-speed continuity')
    base.check(report['soundfontSha256'] == base.BANK and report['sourceUnchanged'] is True and
               report['sourceHash'] in base.PDFS.values(), 'Speed test inputs differ')
    tempos = {'percent50': 30, 'percent75': 45, 'percent83': 49.8, 'percent125': 75,
              'fixed30': 30, 'mixedRates': 45, 'pauseMixedRates': 45,
              'countInResumesHeldNote': 45, 'lateSpeedChange': 30}
    base.true_checks(report, [*tempos, 'loopAfterSpeedChange'], 'live-speed continuity')
    base.check(len(report['trials']) == len(tempos) and {t['id'] for t in report['trials']} == set(tempos),
               'Missing native speed scenarios')
    tap = (OUT / 'playback-corpus/typescript-tests.tap').read_text(encoding='utf8')
    base.check(any(line.startswith('ok ') and 'keep the played tick and sample age through mixed-rate history' in line
                   for line in tap.splitlines()), 'Missing elapsed-sample regression')
    metrics = {}
    for trial in report['trials']:
        name = trial['id']
        positions = trial['positions']
        ticks = [position['currentTick'] for position in positions]
        base.check(ticks and all(b >= a-2 for a, b in zip(ticks, ticks[1:])) and
                   math.isclose(positions[-1]['modifiedTempo'], tempos[name]), f'{name}: tick or tempo mismatch')
        offset = 172800 if name == 'lateSpeedChange' else 0
        base.check(offset < ticks[-1] < offset+3840 and all(n['tick'] == offset for n in trial['attacks']),
                   f'{name}: unexpected attack or wrong observation range')
        start, end = trial['actions'][0]['audioTime'], trial['captureEnd']
        pause = trial.get('paused')
        if pause:
            base.check(start < pause['start'] <= pause['end'] < end, f'{name}: invalid pause window')
        windows = [(start, pause['start']), (pause['end'], end)] if pause else [(start, end)]
        worst_quiet = worst_gap = 0
        for left, right in windows:
            tail = left
            quiet = 0
            frames = [f for f in trial['energy'] if left <= f['audioTime'] < right]
            base.check(len(frames) > 50 and max(f['rms'] for f in frames) > 1e-5, f'{name}: silent or missing capture')
            for frame in frames:
                duration = frame['frames'] / frame['sampleRate']
                base.check(frame['frames'] == 128 and math.isfinite(frame['rms']) and frame['rms'] >= 0 and
                           frame['audioTime'] >= tail-1e-7, f'{name}: invalid PCM frame')
                worst_gap = max(worst_gap, frame['audioTime']-tail)
                tail = frame['audioTime'] + duration
                quiet = quiet + duration if frame['rms'] < 1e-6 else 0
                worst_quiet = max(worst_quiet, quiet)
            worst_gap = max(worst_gap, right-tail)
        base.check(max(worst_quiet, worst_gap) < .03, f'{name}: discontinuous or missing PCM')
        if name in ('percent50', 'fixed30'):
            attack = trial['nextAttack']
            action = trial['actions'][0]
            onset = next(f for f in attack['envelope'] if f['rms'] >= .008)
            elapsed = (onset['audioTime'] - action['audioTime'])*1000
            expected = (3840-action['scoreTick'])*60000/(960*tempos[name])
            base.check(attack['first']['tick'] == 0 and attack['next']['tick'] == 3840 and
                       attack['first']['noteKey'] == attack['next']['noteKey'] and abs(elapsed-expected) < 120,
                       f'{name}: following note pitch or time changed')
        metrics[name] = {'maxQuietMs': round(worst_quiet*1000, 2), 'maxUnobservedMs': round(worst_gap*1000, 2)}
    return {'checks': len(report['checks']), 'nativeTrials': metrics, 'loopAfterSpeedChange': True}


def main():
    result_path = FIXES / 'release-verification.json'
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.unlink(missing_ok=True)
    base.configure('0.1.0-demo.5', 'tab-omr-1.12', result_path)
    package = base.verify_package()
    font = base.verify_soundfont()
    base.PDFS = base.verify_inputs()
    units = base.verify_units()
    base.check(units['typescript'] >= 77 and units['python'] >= 99, 'New defect regressions are missing')
    source_hashes = base.read(OUT / 'playback-corpus/unit-tests.json')['sourceHashes']
    covered = {name.replace('\\', '/') for name in source_hashes}
    base.check({'tests/test_stem_fret.py', 'tests/test_harmonic_warning.py'} <= covered, 'Missing executed stem/AH test coverage')
    scores, playback, passages = base.verify_corpus(base.PDFS)
    base.check(all(f.get('allPagesRendered') is True for f in playback['files']), 'Incomplete PDF rendering')
    base.check(passages >= 100, 'Prior 100-passage coverage must be preserved')
    benchmark, original_audit = base.verify_references(scores, base.PDFS)
    new_audit = verify_new_references(scores)
    desktop = base.verify_desktop(scores)
    audio = base.verify_audio(scores)
    speed = verify_speed()
    dependencies = verify_dependencies()
    result = {'version': base.VERSION, 'recognizer': base.RECOGNIZER,
              'verifiedAt': datetime.now(timezone.utc).isoformat(),
              'scope': 'Three reproducible defect fixes, actual packaged playback and annotated regressions; not unknown-score accuracy.',
              'packageMatchesWorkspace': True, 'workerMatchesBuild': True,
              'frontendSha256': base.FRONTEND, 'workerSha256': base.WORKER,
              **package, 'soundfont': font, 'unitTests': units,
              'files': len(scores), 'pages': sum(len(score['pages']) for score in scores),
              'measures': sum(len(score['measures']) for score in scores), 'passages': passages,
              'audiblePassages': sum(p['audible'] for row in playback['files'] for p in row['passages']),
              'estimatedBars': sum(row['estimatedBars'] for row in playback['files']),
              'benchmark': benchmark, 'previousAuditReference': original_audit, 'newAuditReference': new_audit,
              'desktopChecks': desktop, 'audio': audio, 'liveSpeed': speed, 'dependencies': dependencies,
              'sourcePdfsUnchanged': True, 'researchFilesUnchanged': 442}
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
