"""Compare the actual frozen Python bytecode with the current backend sources."""
from pathlib import Path
import hashlib
import json
import marshal
import sys
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.cache/build-python'))
from PyInstaller.archive.readers import CArchiveReader


def normalize(code):
    return code.replace(co_filename='<source>', co_consts=tuple(
        normalize(value) if isinstance(value, types.CodeType) else value for value in code.co_consts))


worker = ROOT / '.cache/frozen/recognizer/recognizer.exe'
archive = CArchiveReader(str(worker))
modules = archive.open_embedded_archive('PYZ.pyz')
records = []
for source in sorted((ROOT / 'backend').glob('*.py')):
    frozen = marshal.loads(archive.extract('entry')) if source.stem == 'entry' else modules.extract(source.stem)
    current = compile(source.read_bytes(), str(source), 'exec', dont_inherit=True, optimize=0)
    assert normalize(frozen) == normalize(current), f'Stale frozen module: {source.name}'
    records.append({'source': source.name, 'sha256': hashlib.sha256(source.read_bytes()).hexdigest(), 'bytecodeMatches': True})
result = {'version': json.loads((ROOT / 'package.json').read_text(encoding='utf8'))['version'],
          'workerSha256': hashlib.sha256(worker.read_bytes()).hexdigest(), 'modules': len(records), 'allMatch': True, 'records': records}
(ROOT / 'test-results').mkdir(exist_ok=True)
(ROOT / 'test-results/worker-code-verification.json').write_text(json.dumps(result, indent=2), encoding='utf8')
print(json.dumps({key: value for key, value in result.items() if key != 'records'}))
