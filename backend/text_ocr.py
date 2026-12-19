"""Offline Windows OCR, cached outside the source directory."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import fitz


def read_words(page, clip=None, scale=3):
    if sys.platform != 'win32' or os.environ.get('GUITAR_DISABLE_TEXT_OCR') == '1': return []
    area=clip or page.rect
    scale=min(scale,3200/max(area.width,area.height))
    pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=clip,colorspace=fitz.csGRAY,alpha=False)
    raw=pix.tobytes('png'); key=hashlib.sha256(raw).hexdigest()
    cache=Path(os.environ.get('GUITAR_CACHE_DIR',Path(__file__).resolve().parents[1]/'.cache/ocr'))
    cache.mkdir(parents=True,exist_ok=True)
    target=cache/f'{key}.json'
    try: words=json.loads(target.read_text(encoding='utf8'))
    except (OSError,ValueError):
        image=cache/f'{key}.png'; image.write_bytes(raw)
        script=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'text_ocr.ps1'
        try:
            response=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(script),'-ImagePath',str(image)],capture_output=True,text=True,encoding='utf-8-sig',timeout=25,creationflags=subprocess.CREATE_NO_WINDOW)
            if response.returncode: return []
            payload=json.loads(response.stdout)
            words=[w for line in payload.get('lines',[]) for w in line.get('words',[])]
            if words is None: words=[]
            target.write_text(json.dumps(words),encoding='utf8')
        except (OSError,ValueError,subprocess.TimeoutExpired): return []
        finally: image.unlink(missing_ok=True)
    # Pixmap origin includes clip rounding; map each OCR word to PDF points.
    return [{'text':w['text'],'bbox':[(v+(pix.x if i%2==0 else pix.y))/scale for i,v in enumerate(w['bbox'])]} for w in words]
