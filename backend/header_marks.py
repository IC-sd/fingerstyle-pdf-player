"""Read compact printed guitar headers without sending the PDF to an OCR service."""
from functools import lru_cache
from pathlib import Path

import cv2
import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def normalized(mask, width=24):
    return cv2.resize(mask.astype(np.float32), (width, 32), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=8)
def templates(alphabet, fonts, width):
    bank = []
    for name in fonts:
        path = Path('C:/Windows/Fonts') / name
        if not path.exists():
            continue
        font = ImageFont.truetype(str(path), 52)
        for text in alphabet:
            image = Image.new('L', (440, 100))
            ImageDraw.Draw(image).text((5, 5), text, fill=255, font=font)
            if not image.getbbox():
                continue
            cropped = image.crop(image.getbbox())
            bank.append((text, cropped.width / cropped.height, normalized(np.asarray(cropped)/255, width)))
    return bank


def read(mask, alphabet, fonts=('times.ttf', 'timesbd.ttf', 'arial.ttf'), width=24):
    sample = normalized(mask, width)
    scores = {}
    for text, aspect, template in templates(tuple(alphabet), fonts, width):
        score = 2 * np.minimum(sample, template).sum() / (sample.sum() + template.sum() + 1e-5)
        score -= min(.24, abs(np.log(aspect * mask.shape[0] / mask.shape[1])) * .22)
        scores[text] = max(scores.get(text, 0), float(score))
    if not scores:
        return '', 0, 0
    best, *others = sorted(scores, key=scores.get, reverse=True)
    return best, scores[best], scores[best] - (scores[others[0]] if others else 0)


def read_header(ink):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    parts = [(int(x), int(y), int(w), int(h), idx)
             for idx, (x, y, w, h, area) in enumerate(stats[1:], 1) if area >= 6 and h <= 100]
    def glyph(part):
        x, y, w, h, idx = part
        return labels[y:y+h, x:x+w] == idx

    def digits(parts):
        result = ''
        for part in parts:
            char, score, margin = read(glyph(part), '0123456789')
            if score < .65 or margin < .035:
                return ''
            result += char
        return result

    tempos, capos, pitches = set(), set(), {}
    bars = [p for p in parts if 8 <= p[2] <= 55 and p[3] < p[2]*.26]
    for x, y, w, h, _ in bars:
        # Two strokes of the '=' must align, with the note and number on
        # opposite sides. Isolated numbers (a title, copyright, etc.) fail.
        if not any(abs(a-x) <= .13*w and .20*w <= b-y <= .48*w and abs(c-w) <= .16*w
                   for a, b, c, _, _ in bars):
            continue
        left = [p for p in parts if x-2.95*w < p[0] < x-.48*w and p[0]+p[2] < x
                and 1.28*w < p[3] < 2.4*w and abs(p[1]+p[3]/2-y) < .55*w]
        right = sorted(p for p in parts if x+w <= p[0] < x+w*4.45 and .8*w < p[3] < 1.95*w
                       and abs(p[1]+p[3]/2-y) < .53*w)
        if not left or not right or right[0][0] > x + w*1.9:
            continue
        mark = max(left, key=lambda p: p[3])  # the circle encloses a smaller numeral
        mask = glyph(mark)
        if (len(right) in (2, 3) and .23 < mark[2]/mark[3] < .52
                and mask[:, mark[2]//2:].sum(axis=0).max() >= .74*mark[3]
                and mask[-mark[3]//3:, :mark[2]//2].sum() > .035*mask.size
                and all(-1 <= b[0]-a[0]-a[2] < .4*w for a, b in zip(right, right[1:]))):
            number = digits(right)
            if number and 20 <= int(number) <= 300:
                tempos.add(int(number))
        # Circled string label, '=', pitch letter and optional printed flat.
        if not (.85 < mark[2]/mark[3] < 1.16 and 1.45*w < mark[2] < 2.4*w):
            continue
        inside = [p for p in parts if mark[0] < p[0] and p[0]+p[2] < mark[0]+mark[2]
                  and mark[1] < p[1] and p[1]+p[3] < mark[1]+mark[3] and p[3] > .5*mark[3]]
        if len(inside) != 1:
            continue
        string, score, _ = read(glyph(inside[0]), '123456', ('arial.ttf', 'calibri.ttf'))
        letter, similarity, margin = read(glyph(right[0]), 'ABCDEFG', ('times.ttf',))
        if not string or score < .67 or similarity < .70 or margin < .015:
            continue
        if len(right) > 1:
            accidental = glyph(right[1])
            if (len(right) != 2 or right[1][0]-right[0][0]-right[0][2] > .55*w
                    or not .23 < right[1][2]/right[1][3] < .55
                    or accidental[:, :max(1, right[1][2]//3)].sum(axis=0).max() < .77*right[1][3]
                    or accidental[:right[1][3]//3, right[1][2]//2:].any()):
                continue
            letter += 'b'
        pitches.setdefault(string, set()).add(letter)

    # Read the whole preceding label as well as the digit. A number by an
    # unrelated line of text must never turn into a capo suggestion.
    for part in parts:
        x, y, w, h, _ = part
        if not 12 <= h <= 48 or not .26 < w/h < .82 or x < h*4:
            continue
        line = sorted(p for p in parts if x-7.8*h < p[0] < x and p[0]+p[2] < x
                      and .46*h < p[3] < 1.35*h and abs(p[1]+p[3]-(y+h)) <= .35*h)
        if not 5 <= len(line) <= 9 or not .19*h <= x-line[-1][0]-line[-1][2] < .85*h:
            continue
        x0, x1 = line[0][0], line[-1][0]+line[-1][2]
        y0, y1 = min(p[1] for p in line), max(p[1]+p[3] for p in line)
        if not 4.65 < (x1-x0)/h < 6.65:
            continue
        _, score, _ = read(ink[y0:y1,x0:x1], ('Capo. fret', 'Capo fret'), ('times.ttf',), 144)
        if score >= .57 and (number := digits([part])):
            capos.add(int(number))

    result = {}
    if len(tempos) == 1:
        result['bpm'] = tempos.pop()
    if len(capos) == 1:
        result['capo'] = capos.pop()
    if len(pitches) == 6 and all(len(v) == 1 for v in pitches.values()):
        result['tuning'] = ' '.join(f'{s}={next(iter(pitches[s]))}' for s in '123456')
    return result


def printed_settings(page, staffs):
    if not staffs or not page.get_image_info():
        return {}
    top = min(staff['ys'][0] for staff in staffs)
    clip = fitz.Rect(0, 0, page.rect.width, min(top, page.rect.height*.55))
    if clip.is_empty:
        return {}
    reads = []
    for width in (2380, 2975):
        scale = min(width / page.rect.width, (7_000_000 / (clip.width*clip.height))**.5)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csGRAY, alpha=False)
        ink = (np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 170).astype(np.uint8)
        reads.append(read_header(ink))
    return {k: v for k, v in reads[0].items() if reads[1].get(k) == v}
