"""Read-only PDF inventory; all generated evidence stays in this workspace."""
from pathlib import Path
import hashlib
import json
import fitz

SOURCE = Path(r"D:\yingyong\吉他")
OUTPUT = Path(__file__).resolve().parent
PREVIEWS = OUTPUT / "previews"
PREVIEWS.mkdir(parents=True, exist_ok=True)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

selected = ["晴天", "纯六线谱", "老人と海", "溯", "Flower Dance", "Amnesia", "撒野", "拼凑"]
records = []
for index, path in enumerate(sorted(SOURCE.glob("*.pdf")), 1):
    before = digest(path)
    with fitz.open(path) as doc:
        pages = []
        for number, page in enumerate(doc, 1):
            text = page.get_text()
            pages.append({
                "page": number,
                "size_pt": [round(page.rect.width, 2), round(page.rect.height, 2)],
                "text_characters": len(text.strip()),
                "image_instances": len(page.get_image_info()),
                "vector_paths": len(page.get_drawings()),
                "text_excerpt": text[:1600],
            })
        previews = []
        if any(keyword in path.name for keyword in selected):
            target = PREVIEWS / f"sample_{index:02d}_p1.png"
            scale = min(1.6, 1400 / doc[0].rect.width)
            doc[0].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).save(target)
            previews.append(str(target))
        records.append({
            "name": path.name,
            "source": str(path),
            "bytes": path.stat().st_size,
            "page_count": len(doc),
            "metadata": doc.metadata,
            "pages": pages,
            "previews": previews,
            "sha256_before": before,
        })
    records[-1]["sha256_after"] = digest(path)
    records[-1]["unchanged"] = before == records[-1]["sha256_after"]

result = {"source": str(SOURCE), "file_count": len(records), "page_count": sum(r["page_count"] for r in records), "files": records}
(OUTPUT / "pdf_audit.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Files: {result['file_count']}, pages: {result['page_count']}; all hashes unchanged: {all(r['unchanged'] for r in records)}")
for r in records:
    print(json.dumps({"name": r["name"], "pages": r["page_count"], "text_chars": sum(p["text_characters"] for p in r["pages"]), "images": sum(p["image_instances"] for p in r["pages"]), "vectors": sum(p["vector_paths"] for p in r["pages"]), "previews": r["previews"]}, ensure_ascii=False))
