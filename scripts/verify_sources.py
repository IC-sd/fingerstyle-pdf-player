"""Read-only comparison against the initial PDF inventory and SHA-256 values."""
from pathlib import Path
import hashlib
import json
ROOT = Path(__file__).resolve().parents[1]
original = json.loads((ROOT / 'research/pdf_audit.json').read_text(encoding='utf8'))
records = []
for item in original['files']:
    source = Path(item['source'])
    current = hashlib.sha256(source.read_bytes()).hexdigest()
    records.append({'name': source.name, 'sha256': current, 'matchesInitial': current == item['sha256_before']})
names = {p.name for p in Path(original['source']).glob('*.pdf')}
assert names == {r['name'] for r in records}, 'Source PDF inventory changed'
assert all(r['matchesInitial'] for r in records), 'Source PDF content changed'
result = {'files': len(records), 'pages': original['page_count'], 'allUnchanged': True, 'records': records}
(ROOT / 'test-results/source-integrity.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
print(json.dumps({k: v for k, v in result.items() if k != 'records'}))
