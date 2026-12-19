"""Re-read printed rhythm against the frozen 1.5 corpus without changing sources."""
from pathlib import Path
import json
import sys
import fitz
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from printed_rhythm import recover_page

root = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'test-results/baseline-1.5/playback-corpus/scores'
target = root / 'test-results/printed-rhythm-1.6'
target.mkdir(parents=True, exist_ok=True)
report = []
for file in sorted(source.glob('score-*.json')):
    score = json.loads(file.read_text(encoding='utf-8'))
    with fitz.open(Path(r'D:\yingyong\吉他') / score['fileName']) as pdf:
        for p in pdf:
            recover_page(p, [m for m in score['measures'] if m['page'] == p.number])
    recovered = [m['number'] for m in score['measures'] if m.get('rhythmRecovery')]
    row = {'file': score['fileName'], 'recovered': recovered}
    report.append(row)
    (target / file.name).write_text(json.dumps(score, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(row, ensure_ascii=False), flush=True)
(target / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
