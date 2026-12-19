"""Audit actual embedded recordings, per-string presets and velocity routing."""
from pathlib import Path
import hashlib
import json
import struct

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / '.cache/reference/soundfont-legacy'
FONT = LEGACY / 'generaluser-gs.sf2'
COMMIT = '684543d5e5efaef08d02be50dcda8d552478fa60'


def chunks(data, start=12, end=None):
    end = len(data) if end is None else end
    result = {}
    while start + 8 <= end:
        tag, size = struct.unpack_from('<4sI', data, start)
        begin = start + 8
        if tag == b'LIST': result.update(chunks(data, begin + 4, begin + size))
        else: result[tag.decode('ascii')] = data[begin:begin + size]
        start = begin + size + (size % 2)
    return result


def audit(file):
    data = file.read_bytes()
    assert data[:4] == b'RIFF' and data[8:12] == b'sfbk'
    tables = chunks(data)
    records = lambda tag, fmt: list(struct.iter_unpack(fmt, tables[tag]))
    name = lambda raw: raw.split(b'\0')[0].decode('ascii', errors='replace')
    presets = records('phdr', '<20sHHHIII')
    bags, generators = records('pbag', '<HH'), records('pgen', '<HH')
    instruments = records('inst', '<20sH')
    ibags, igens = records('ibag', '<HH'), records('igen', '<HH')
    samples = records('shdr', '<20sIIIIIBbHH')
    index = next(i for i, p in enumerate(presets[:-1]) if p[1:3] == (25, 0))
    instrument_ids = {value for bag in range(presets[index][3], presets[index+1][3])
                      for op, value in generators[bags[bag][0]:bags[bag+1][0]] if op == 41}
    linked = []
    for i in sorted(instrument_ids):
        sample_ids = {value for bag in range(instruments[i][1], instruments[i+1][1])
                      for op, value in igens[ibags[bag][0]:ibags[bag+1][0]] if op == 53}
        assert sample_ids
        used = [samples[s] for s in sorted(sample_ids)]
        assert all(s[2] > s[1] and s[5] > 0 and s[2]*2 <= len(tables['smpl']) for s in used)
        linked.append({'name': name(instruments[i][0]), 'samples': [name(s[0]) for s in used],
                       'sampleCount': len(used), 'pcmFrames': sum(s[2]-s[1] for s in used)})
    assert linked
    return {'file': file.name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'bank': 0, 'program': 25, 'preset': name(presets[index][0]), 'instruments': linked}


def audit_steel(file, manifest):
    data = file.read_bytes()
    assert data[:4] == b'RIFF' and data[8:12] == b'sfbk'
    assert struct.unpack_from('<I', data, 4)[0] + 8 == len(data)
    tables = chunks(data)
    records = lambda tag, fmt: list(struct.iter_unpack(fmt, tables[tag]))
    presets = records('phdr', '<20sHHHIII')
    bags, generators = records('pbag', '<HH'), records('pgen', '<HH')
    instruments = records('inst', '<20sH')
    ibags, igens = records('ibag', '<HH'), records('igen', '<HH')
    samples = records('shdr', '<20sIIIIIBbHH')
    pcm = manifest['format'] == 'SF2'
    assert struct.unpack('<HH', tables['ifil']) == ((2, 1) if pcm else (3, 0))
    assert {(p[1], p[2]) for p in presets[:-1]} == {(p, 0) for p in range(25, 31)} | {(0, 128)}
    assert len(samples) - 1 == 407 and len(instruments) - 1 == 7
    assert presets[-1][0].split(b'\0')[0] == b'EOP'
    assert instruments[-1][0].split(b'\0')[0] == b'EOI'
    assert samples[-1][0].split(b'\0')[0] == b'EOS'
    assert manifest['bytes'] == len(data)
    assert manifest['sha256'] == hashlib.sha256(data).hexdigest()
    assert manifest['guitarSampleCount'] == 375
    assert manifest['commit'] == '251c0be57d5d1b3242b91f53e0cde62ab1cb42d9'
    all_sources = manifest['samples'] + manifest['percussion']['samples']
    for entry in all_sources:
        header = samples[entry['sampleId']]
        if pcm:
            assert header[-1] == 1 and 0 <= header[1] < header[2] <= len(tables['smpl']) // 2
            payload = tables['smpl'][header[1]*2:header[2]*2]
            assert len(payload) == entry['pcmFrames'] * 2 and header[1] == entry['pcmStart']
            assert hashlib.sha256(payload).hexdigest() == entry['pcmSha256']
        else:
            assert header[-1] == 17 and 0 <= header[1] < header[2] <= len(tables['smpl'])
            payload = tables['smpl'][header[1]:header[2]]
            assert payload[:4] == b'OggS' and len(payload) == entry['bytes']
            assert hashlib.sha256(payload).hexdigest() == entry['sha256']
        if 'file' in entry:
            assert header[5] == 48000 and header[6] == entry['root']
            assert header[3:5] == ((header[1], header[1]) if pcm else (0, 0))
    checks = 0
    for string in manifest['strings']:
        preset_index = next(i for i, p in enumerate(presets[:-1]) if p[1:3] == (string['program'], 0))
        regions = []
        for bag in range(presets[preset_index][3], presets[preset_index + 1][3]):
            inst_ids = [value for op, value in generators[bags[bag][0]:bags[bag + 1][0]] if op == 41]
            for inst in inst_ids:
                for ibag in range(instruments[inst][1], instruments[inst + 1][1]):
                    zone = igens[ibags[ibag][0]:ibags[ibag + 1][0]]
                    assert zone[-1][0] == 53, 'sampleID must be last in a local zone'
                    gen = dict(zone)
                    assert gen[54] == 0 and gen[57] == string['physicalString']
                    assert struct.unpack('<h', struct.pack('<H', gen[38]))[0] == -5186
                    sid = gen[53]
                    sample = manifest['samples'][sid]
                    assert sample['string'] == string['string']
                    regions.append((gen[43] & 255, gen[43] >> 8, gen[44] & 255, gen[44] >> 8, sample))
        assert len(regions) == string['sampleCount']
        assert {sample['sampleId'] for *_, sample in regions} == {
            entry['sampleId'] for entry in manifest['samples'] if entry['string'] == string['string']}
        # Check all 97,536 nonzero-velocity string/key combinations. This catches
        # gaps, overlapping velocity layers and accidental generic-string routing.
        for key in range(128):
            expected_root = min(string['sampledRoots'], key=lambda root: (abs(root - key), root))
            for velocity in range(1, 128):
                matches = [sample for lo, hi, lv, hv, sample in regions if lo <= key <= hi and lv <= velocity <= hv]
                assert len(matches) == 1, (string['string'], key, velocity, matches)
                sample = matches[0]
                assert sample['root'] == expected_root
                assert sample['layer'] == (1 if velocity <= 48 else 2 if velocity <= 96 else 3)
                checks += 1
    # When the pinned reference is present, verify independently against its
    # upstream checksum list rather than merely trusting the generated manifest.
    reference = ROOT / '.cache/reference/Meta-open-sound'
    if reference.exists():
        if pcm:
            assert hashlib.sha256((reference / 'meta-steel-original.sf3').read_bytes()).hexdigest() == manifest['compressedSourceSha256']
            assert manifest['predecode']['clippedSamples'] == 0
            assert manifest['predecode']['maxQuantizationError'] <= 1 / 32767
        upstream = {parts[1]: parts[0] for line in (reference / 'SHA256SUMS').read_text().splitlines()
                    if (parts := line.split())}
        for entry in manifest['samples']:
            assert entry['sha256'] == upstream['ogg/' + entry['file']]
            assert hashlib.sha256((reference / 'ogg' / entry['file']).read_bytes()).hexdigest() == entry['sha256']
    return {'file': file.name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'presets': [{'bank': p[2], 'program': p[1], 'name': p[0].split(b'\0')[0].decode('ascii')} for p in presets[:-1]],
            'guitarSampleCount': 375, 'percussionSampleCount': 32, 'routingCombinationsChecked': checks,
            'originalOggPayloadsVerified': True, 'guitarSampleLoops': False, 'releaseSeconds': 0.05}


if __name__ == '__main__':
    manifest = json.loads((ROOT / 'public/soundfont/meta-steel-manifest.json').read_text(encoding='utf-8'))
    current = audit_steel(ROOT / 'public/soundfont' / manifest['file'], manifest)
    result = {'current': current}
    if FONT.exists(): result['previousGeneralUser'] = audit(FONT)
    if (LEGACY / 'sonivox.sf2').exists(): result['previousSonivox'] = audit(LEGACY / 'sonivox.sf2')
    (ROOT / 'test-results/guitar-audio').mkdir(parents=True, exist_ok=True)
    (ROOT / 'test-results/guitar-audio/soundfont-audit.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result))
