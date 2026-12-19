from pathlib import Path
import sys
import hashlib
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from recognizer import recognize

sys.stdout.reconfigure(encoding="utf-8")
directory = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"D:\yingyong\吉他")
records = []
for path in sorted(directory.glob("*.pdf")):
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    score = recognize(path)
    record = {"name": path.name, "pages": len(score["pages"]), "measures": len(score["measures"]), "ready": sum(m["status"] == "ready" for m in score["measures"]), "settingsConfirmed": score["settingsConfirmed"], "sourceUnchanged": before == hashlib.sha256(path.read_bytes()).hexdigest()}
    records.append(record)
    print(json.dumps(record, ensure_ascii=False))
output = Path(__file__).resolve().parents[1] / "test-results"
output.mkdir(exist_ok=True)
(output / "pdf-corpus.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
assert records and all(r["sourceUnchanged"] for r in records)
