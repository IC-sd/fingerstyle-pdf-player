"""Package unmodified CC0 per-string guitar recordings for alphaTab's SF3 player.

This is a RIFF/SoundFont container builder, not a synthesizer. Original OGG
payloads, pitches and velocity layers remain intact. The only legacy samples
reachable from a preset are SONiVOX's Standard percussion kit.
"""
from pathlib import Path
import hashlib
import json
import math
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / '.cache/reference/Meta-open-sound'
OUTPUT = ROOT / 'public/soundfont'
NAME = 'meta-steel-guitar.sf3'
STRINGS = ['HighE', 'B', 'G', 'D', 'A', 'LowE']
LAYERS = [(1, 48), (49, 96), (97, 127)]
COMMIT = '251c0be57d5d1b3242b91f53e0cde62ab1cb42d9'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fetch_sources():
    """Populate the ignored local cache from one pinned, checksummed revision."""
    from concurrent.futures import ThreadPoolExecutor
    from urllib.request import urlopen
    from time import sleep

    base = f'https://raw.githubusercontent.com/facebookincubator/Meta-open-sound/{COMMIT}/systems/instruments/meta-steel-guitar/'
    (REFERENCE / 'ogg').mkdir(parents=True, exist_ok=True)

    def fetch(name, digest):
        target = REFERENCE / name
        if target.is_file() and sha(target.read_bytes()) == digest:
            return
        for attempt in range(3):
            try:
                with urlopen(base + name, timeout=30) as response:
                    data = response.read(2_000_000)
                if sha(data) != digest:
                    raise ValueError(f'Unexpected content for {name}')
                target.write_bytes(data)
                return
            except (OSError, ValueError):
                if attempt == 2:
                    raise
                sleep(2 ** attempt)

    fetch('SHA256SUMS', '427965efa0d4df08b2e753cfaacd629db914909a92d92ac99daf5869de80beb9')
    entries = [line.split(maxsplit=1) for line in (REFERENCE / 'SHA256SUMS').read_text().splitlines() if line.strip()]
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(fetch, name, digest) for digest, name in entries
                if name in ('LICENSE', 'manifest.json', 'meta-steel-guitar.sfz')
                or re.fullmatch(r'ogg/[A-Za-z0-9_]+\.ogg', name)]
        for i, job in enumerate(jobs, 1):
            job.result()
            if i % 50 == 0 or i == len(jobs):
                print(f'Checked {i}/{len(jobs)} source files', flush=True)
    (REFERENCE / 'revision.json').write_text(json.dumps({'sha': COMMIT, 'url': f'https://github.com/facebookincubator/Meta-open-sound/commit/{COMMIT}'}))


def chunks(data, start=12, end=None):
    """Read the non-overlapping RIFF tables used by a SoundFont."""
    end = len(data) if end is None else end
    tables = {}
    while start + 8 <= end:
        tag, size = struct.unpack_from('<4sI', data, start)
        begin = start + 8
        assert begin + size <= end, (tag, size)
        if tag == b'LIST':
            tables.update(chunks(data, begin + 4, begin + size))
        else:
            tables[tag.decode('ascii')] = data[begin:begin + size]
        start = begin + size + size % 2
    return tables


def chunk(tag, data):
    return tag.encode('ascii') + struct.pack('<I', len(data)) + data + bytes(len(data) % 2)


def table(tag, fmt, rows):
    return chunk(tag, b''.join(struct.pack(fmt, *row) for row in rows))


def text_chunk(tag, value):
    return chunk(tag, value.encode('ascii') + b'\0')


def fixed_name(value):
    return value.encode('ascii')[:19].ljust(20, b'\0')


def word(value):
    return int(value) & 0xffff


def ogg_info(data):
    """Read Vorbis identification and the final granule without decoding audio."""
    assert data[:4] == b'OggS'
    ident = data.index(b'\x01vorbis')
    channels = data[ident + 11]
    rate = struct.unpack_from('<I', data, ident + 12)[0]
    cursor, frames = 0, 0
    while cursor < len(data):
        assert data[cursor:cursor + 4] == b'OggS'
        granule = struct.unpack_from('<Q', data, cursor + 6)[0]
        if granule != 0xffffffffffffffff:
            frames = max(frames, granule)
        count = data[cursor + 26]
        cursor += 27 + count + sum(data[cursor + 27:cursor + 27 + count])
    assert cursor == len(data) and frames > 0 and channels == 1 and rate > 0
    return channels, rate, frames


def note_midi(note):
    match = re.fullmatch(r'([A-G])(s?)(-?\d+)', note)
    assert match, note
    letter, sharp, octave = match.groups()
    return (int(octave) + 1) * 12 + {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}[letter] + bool(sharp)


def source_samples():
    assert json.loads((REFERENCE / 'revision.json').read_text())['sha'] == COMMIT
    upstream = json.loads((REFERENCE / 'manifest.json').read_text())
    expected = {}
    for line in (REFERENCE / 'SHA256SUMS').read_text().splitlines():
        digest, file = line.split(maxsplit=1)
        expected[file.strip()] = digest
    samples = []
    for entry in upstream['samples']:
        filename = Path(entry['file']).with_suffix('.ogg').name
        data = (REFERENCE / 'ogg' / filename).read_bytes()
        assert sha(data) == expected['ogg/' + filename], filename
        match = re.fullmatch(r'INSGuitarSteel_String(HighE|LowE|A|B|D|G)_Vel(0[123])_([A-G]s?\d)_01.ogg', filename)
        assert match, filename
        string, layer, pitch = match.groups()
        channels, rate, frames = ogg_info(data)
        samples.append({'file': filename, 'string': string, 'layer': int(layer), 'root': note_midi(pitch),
                        'sha256': sha(data), 'bytes': len(data), 'rate': rate, 'frames': frames, 'data': data})
    assert len(samples) == 375
    # Check the actual upstream per-string SFZ regions, rather than infer that
    # a filename exists at every semitone (Low E B2 is absent upstream).
    sfz = (REFERENCE / 'meta-steel-guitar.sfz').read_text()
    by_file = {s['file']: s for s in samples}
    per_string = sfz[sfz.index('<master> lochan=2'):]
    regions = re.findall(r'<region> key=(\d+) sample=([^\s]+)', per_string)
    assert len(regions) == 375
    for key, filename in regions:
        assert by_file[filename]['root'] == int(key)
    return samples


def build():
    samples = source_samples()
    source = ROOT / 'node_modules/@coderline/alphatab/dist/soundfont/sonivox.sf3'
    old = chunks(source.read_bytes())
    records = lambda tag, fmt: list(struct.iter_unpack(fmt, old[tag]))
    old_presets = records('phdr', '<20sHHHIII')
    old_pbags, old_pgens = records('pbag', '<HH'), records('pgen', '<HH')
    old_insts, old_ibags = records('inst', '<20sH'), records('ibag', '<HH')
    old_igens, old_imods = records('igen', '<HH'), records('imod', '<HHhHH')
    old_shdrs = records('shdr', '<20sIIIIIBbHH')
    drum_index = next(i for i, p in enumerate(old_presets[:-1]) if p[1:3] == (0, 128))
    drum_insts = set()
    for bag in range(old_presets[drum_index][3], old_presets[drum_index + 1][3]):
        for op, value in old_pgens[old_pbags[bag][0]:old_pbags[bag + 1][0]]:
            if op == 41:
                drum_insts.add(value)
    assert len(drum_insts) == 1
    drum_inst = next(iter(drum_insts))
    drum_zones = []
    for bag in range(old_insts[drum_inst][1], old_insts[drum_inst + 1][1]):
        gens = old_igens[old_ibags[bag][0]:old_ibags[bag + 1][0]]
        mods = old_imods[old_ibags[bag][1]:old_ibags[bag + 1][1]]
        drum_zones.append((gens, mods))
    drum_ids = sorted({value for gens, _ in drum_zones for op, value in gens if op == 53})
    assert len(drum_ids) == 32

    # SF3 mono compressed shdr offsets are BYTE offsets into smpl. Loop offsets
    # remain decoded frames. We retain each original OGG bit for bit.
    smpl = bytearray()
    shdrs = []
    for index, sample in enumerate(samples):
        start = len(smpl)
        smpl.extend(sample.pop('data'))
        sample['sampleId'] = index
        sample['startByte'] = start
        sample['endByte'] = len(smpl)
        shdrs.append((fixed_name(f"{sample['string']}-{sample['layer']}-{sample['root']}"), start, len(smpl), 0, 0,
                      sample['rate'], sample['root'], 0, 0, 17))
    drum_map = {}
    drum_samples = []
    for old_id in drum_ids:
        header = list(old_shdrs[old_id])
        assert header[-1] == 17, 'Only mono SF3 samples are supported by this extraction'
        data = old['smpl'][header[1]:header[2]]
        channels, rate, frames = ogg_info(data)
        start = len(smpl)
        smpl.extend(data)
        drum_map[old_id] = len(shdrs)
        drum_samples.append({'sourceSampleId': old_id, 'sampleId': len(shdrs), 'bytes': len(data),
                             'sha256': sha(data), 'frames': frames, 'rate': rate})
        header[1], header[2] = start, len(smpl)
        shdrs.append(tuple(header))

    presets, pbags, pgens = [], [], []
    insts, ibags, igens, imods = [], [], [], []
    string_manifest = []
    release_timecents = round(1200 * math.log2(0.05))
    for physical, string in enumerate(STRINGS, 1):
        program = 24 + physical
        inst_id = len(insts)
        presets.append((fixed_name(f'Steel String {physical} {string}'), program, 0, len(pbags), 0, 0, 0))
        pbags.append((len(pgens), 0))
        pgens.append((41, inst_id))
        insts.append((fixed_name(f'Meta {string}'), len(ibags)))
        roots = sorted({s['root'] for s in samples if s['string'] == string})
        regions = []
        for layer, (low_velocity, high_velocity) in enumerate(LAYERS, 1):
            layer_samples = sorted((s for s in samples if s['string'] == string and s['layer'] == layer), key=lambda s: s['root'])
            assert [s['root'] for s in layer_samples] == roots
            for position, sample in enumerate(layer_samples):
                low_key = (roots[position - 1] + roots[position]) // 2 + 1 if position else 0
                high_key = (roots[position] + roots[position + 1]) // 2 if position + 1 < len(roots) else 127
                ibags.append((len(igens), len(imods)))
                igens.extend([(43, low_key | high_key << 8), (44, low_velocity | high_velocity << 8),
                              (34, word(-12000)), (38, word(release_timecents)), (54, 0), (57, physical),
                              (53, sample['sampleId'])])
                regions.append({'sampleId': sample['sampleId'], 'root': sample['root'],
                                'keys': [low_key, high_key], 'velocities': [low_velocity, high_velocity]})
        string_manifest.append({'physicalString': physical, 'string': string, 'bank': 0, 'program': program,
                                'sampledRoots': roots, 'sampleCount': len(roots) * 3, 'regions': regions})
    drum_inst_id = len(insts)
    presets.append((fixed_name('Standard Percussion'), 0, 128, len(pbags), 0, 0, 0))
    pbags.append((len(pgens), 0))
    pgens.append((41, drum_inst_id))
    insts.append((fixed_name('Sonivox Standard'), len(ibags)))
    for gens, mods in drum_zones:
        ibags.append((len(igens), len(imods)))
        igens.extend((op, drum_map[value] if op == 53 else value) for op, value in gens)
        imods.extend(mods)
    presets.append((fixed_name('EOP'), 0, 0, len(pbags), 0, 0, 0))
    pbags.append((len(pgens), 0))
    pgens.append((0, 0))
    insts.append((fixed_name('EOI'), len(ibags)))
    ibags.append((len(igens), len(imods)))
    igens.append((0, 0))
    imods.append((0, 0, 0, 0, 0))
    shdrs.append((fixed_name('EOS'), len(smpl), len(smpl), 0, 0, 0, 0, 0, 0, 0))
    info = chunk('ifil', struct.pack('<HH', 3, 0))
    info += text_chunk('isng', 'EMU8000') + text_chunk('INAM', 'Meta Steel Guitar - Six Strings')
    info += text_chunk('ICOP', 'Guitar CC0-1.0 Meta Open Sound; percussion Apache-2.0 Sonic Network Inc.')
    info += text_chunk('ICMT', f'Original OGG payloads from Meta-open-sound commit {COMMIT}.')
    info += text_chunk('ISFT', 'Xianjian reproducible SF3 packager')
    pdta = table('phdr', '<20sHHHIII', presets) + table('pbag', '<HH', pbags)
    pdta += table('pmod', '<HHhHH', [(0, 0, 0, 0, 0)]) + table('pgen', '<HH', pgens)
    pdta += table('inst', '<20sH', insts) + table('ibag', '<HH', ibags)
    pdta += table('imod', '<HHhHH', imods) + table('igen', '<HH', igens)
    pdta += table('shdr', '<20sIIIIIBbHH', shdrs)
    body = b'sfbk' + chunk('LIST', b'INFO' + info) + chunk('LIST', b'sdta' + chunk('smpl', bytes(smpl))) + chunk('LIST', b'pdta' + pdta)
    data = b'RIFF' + struct.pack('<I', len(body)) + body
    OUTPUT.mkdir(exist_ok=True, parents=True)
    (OUTPUT / NAME).write_bytes(data)
    (OUTPUT / 'Meta-open-sound-CC0-LICENSE.txt').write_bytes((REFERENCE / 'LICENSE').read_bytes())
    sonivox_notice = (source.parent / 'LICENSE').read_text(encoding='utf-8')
    apache_text = (ROOT / 'node_modules/pdfjs-dist/LICENSE').read_text(encoding='utf-8')
    (OUTPUT / 'Sonivox-LICENSE.txt').write_text(sonivox_notice + '\n' + apache_text, encoding='utf-8')
    manifest = {
        'name': 'Meta Steel Guitar - Six Strings', 'file': NAME, 'format': 'SF3', 'bytes': len(data), 'sha256': sha(data),
        'repository': 'https://github.com/facebookincubator/Meta-open-sound', 'commit': COMMIT,
        'license': 'CC0-1.0', 'licenseFile': 'Meta-open-sound-CC0-LICENSE.txt',
        'sourceFormat': 'Original mono OGG Vorbis previews; no re-encoding, normalization, trimming or looping',
        'mapping': 'Upstream per-string SFZ roots and switched 1-48 / 49-96 / 97-127 velocity layers; nearest same-string sample outside recorded keys',
        'releaseSeconds': 0.05, 'exclusiveClass': 'One class per physical string; new attack fades the preceding voice',
        'engineDifferences': ['alphaTab native linear velocity gain replaces SFZ amp_velcurve',
                              'SFZ pitch_random and amp_random are omitted; no artificial round robin'],
        'guitarSampleCount': len(samples), 'guitarOggBytes': sum(s['bytes'] for s in samples),
        'guitarDecodedFrames': sum(s['frames'] for s in samples), 'strings': string_manifest, 'samples': samples,
        'percussion': {'source': '@coderline/alphatab 1.8.4 sonivox.sf3', 'sourceSha256': sha(source.read_bytes()),
                       'bank': 128, 'program': 0, 'sampleCount': len(drum_samples),
                       'license': 'Apache-2.0', 'licenseFile': 'Sonivox-LICENSE.txt', 'samples': drum_samples},
    }
    (OUTPUT / 'meta-steel-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: manifest[key] for key in ['file', 'bytes', 'sha256', 'guitarSampleCount', 'guitarOggBytes', 'guitarDecodedFrames']}))


if __name__ == '__main__':
    if '--fetch' in sys.argv:
        fetch_sources()
    build()
