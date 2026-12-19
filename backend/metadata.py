"""Read mixed text/image headers and keep circled string labels spatially paired."""
import re

import fitz


def detect_capo(text):
    match = re.search(r'capo\.?\s*(?:fret\s*)?(\d+|[IVXl]+)\b', text, re.I)
    roman = bool(match and not match[1].isdigit())
    values = dict(zip(('I','II','III','IV','V','VI','VII','VIII','IX','X','XI','XII'), range(1,13)))
    value = (values.get(match[1].replace('l', 'I').upper(), 0) if roman else int(match[1])) if match else 0
    return value, match, roman


def words_to_lines(words):
    rows = []
    for word in sorted(words, key=lambda w: ((w['bbox'][1] + w['bbox'][3]) / 2, w['bbox'][0])):
        y = (word['bbox'][1] + word['bbox'][3]) / 2
        height = word['bbox'][3] - word['bbox'][1]
        row = next((row for row in reversed(rows) if abs(y - row['y']) <= max(2, min(row['height'], height) * .5)), None)
        if row is None:
            rows.append({'y': y, 'height': height, 'words': [word]})
        else:
            row['words'].append(word)
    lines = [' '.join(w['text'] for w in sorted(row['words'], key=lambda w: w['bbox'][0])) for row in rows]
    text = '\n'.join(lines)
    text = re.sub(r'\b([A-G])\s+([#♯b♭])\s*([0-8])?\b', lambda m: m[1] + m[2] + (m[3] or ''), text)
    text = re.sub(r'\b([A-G](?:[#♯b♭])?)\s+([0-8])\b', r'\1\2', text)
    # OCR can omit '=' between a circled string number and its pitch. Require
    # the actual circle/string label and a nearby note on the same baseline.
    pairs = []
    circled = '①②③④⑤⑥'
    for row in rows:
        ordered = sorted(row['words'], key=lambda w: w['bbox'][0])
        for i, word in enumerate(ordered):
            match = re.fullmatch(r'[①②③④⑤⑥]|第?([1-6])弦', word['text'].strip())
            if not match: continue
            string = str(circled.index(word['text'].strip()) + 1) if word['text'].strip() in circled else match[1]
            following = ordered[i + 1:i + 5]
            height = max(1, word['bbox'][3] - word['bbox'][1])
            following = [w for w in following if 0 <= w['bbox'][0] - word['bbox'][2] <= height * 4]
            value = ''.join(w['text'] for w in following).strip('=:： ')
            note = re.match(r'^([A-G](?:[#♯b♭])?[0-8]?)(?![A-Za-z0-9#])', value)
            if note: pairs.append(f'{string}={note[1]}')
    return text + ('\n' + '\n'.join(pairs) if pairs else '')


def header_text(page, staffs):
    images = page.get_image_info()
    if not images: return ''
    top = min((s['ys'][0] + s['gap'] * .2 for s in staffs), default=page.rect.height * .45)
    height = min(page.rect.height * .55, max(24, top))
    if not any(image['bbox'][1] < height and image['bbox'][2] - image['bbox'][0] > page.rect.width * .08 for image in images):
        return ''
    from text_ocr import read_words
    # Reuse full-page OCR when available; a tight crop can remove notation
    # context and existing caches already contain reliable header words.
    words = read_words(page)
    words = [word for word in words if (word['bbox'][1] + word['bbox'][3]) / 2 <= height]
    # Whole-page OCR can read a title while missing a tiny tempo annotation.
    # Always check the header separately; neither source is a complete fallback.
    cropped = read_words(page, clip=fitz.Rect(0, 0, page.rect.width, height))
    return '\n'.join(dict.fromkeys([words_to_lines(words), words_to_lines(cropped)]))
