"""Music glyph templates from the bundled OFL Bravura font."""
from functools import lru_cache
from pathlib import Path
import sys
import cv2
import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont

def normalize(mask):
    ys, xs = np.where(mask > 0)
    out = np.zeros((40, 32), np.float32)
    if not len(xs): return out
    cut = mask[ys.min():ys.max()+1, xs.min():xs.max()+1]
    scale = min(36 / cut.shape[0], 28 / cut.shape[1])
    small = cv2.resize(cut.astype(np.float32), (max(1, round(cut.shape[1]*scale)), max(1, round(cut.shape[0]*scale))))
    y, x = (40-small.shape[0])//2, (32-small.shape[1])//2
    out[y:y+small.shape[0], x:x+small.shape[1]] = small
    return out

@lru_cache(maxsize=8)
def glyph_bank(codes):
    font = ImageFont.truetype(str(Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'assets/Bravura.otf'), 72)
    names, masks = [], []
    for code in codes:
        # Music-font bearings can put the lower part of a rest beyond a fixed
        # text canvas. Render the complete glyph, including its lower hook.
        left, top, right, bottom = font.getbbox(chr(code))
        picture = Image.new('L', (right-left+8, bottom-top+8))
        ImageDraw.Draw(picture).text((4-left, 4-top), chr(code), font=font, fill=255)
        mask = normalize((np.asarray(picture) > 100).astype(np.uint8))
        for dx, dy in ((0,0),(1,0),(-1,0),(0,1),(0,-1)):
            names.append(code); masks.append(np.roll(mask, (dy,dx), (0,1)))
    return names, np.stack(masks)

def classify(mask, codes):
    names, bank = glyph_bank(tuple(codes))
    sample = normalize(mask)
    scores = 2*np.minimum(bank, sample[None]).sum(axis=(1,2))/(bank.sum(axis=(1,2))+sample.sum()+1e-6)
    best = {code: float(scores[[i for i,n in enumerate(names) if n==code]].max()) for code in codes}
    ordered = sorted(best, key=best.get, reverse=True)
    return ordered[0], best[ordered[0]], best[ordered[0]]-best[ordered[1]] if len(ordered)>1 else 1


def outlined_rests(page, staff, drawings):
    """Read independent filled quarter- and eighth-rest outlines without staff-line cuts.

    PDF-to-GP5's rest-size limits narrow the candidates. The complete outline
    must also match the music glyph at two sizes; spacing or a short bar never
    creates a rest. Other outline durations remain unsupported.
    """
    gap, rows = staff['gap'], staff['ys']
    result, seen = [], set()
    for drawing in drawings:
        box = drawing['rect']
        if (drawing.get('fill') is None or drawing.get('type') not in ('f', 'fs')
                or not gap*.5 <= box.width <= gap*.82
                or not gap*1.02 <= box.height <= gap*2.3
                or not staff['left']+gap*2 < box.x0 < box.x1 < staff['right']
                or abs((box.y0+box.y1-rows[0]-rows[-1])/2) > gap*1.2
                or not drawing['items'] or any(item[0] not in ('l', 'c') for item in drawing['items'])):
            continue
        key = tuple(round(v/gap, 2) for v in box)
        if key in seen: continue
        seen.add(key)
        eighth = box.height < 1.32*gap
        if not eighth and box.height < 1.7*gap: continue
        matches = []
        # Isolate the actual path. Removing staff lines from a page render
        # also erases the thin lower hook, making a real rest unrecognizable.
        with fitz.open() as isolated:
            target = isolated.new_page(width=page.rect.width, height=page.rect.height)
            shape = target.new_shape()
            for kind, *points in drawing['items']:
                if kind == 'l': shape.draw_line(*points)
                else: shape.draw_bezier(*points)
            shape.finish(color=None, fill=(0, 0, 0), even_odd=drawing.get('even_odd', False),
                         closePath=drawing.get('closePath', False))
            shape.commit()
            for scale in (3, 4):
                pix = target.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=box+(-.5, -.5, .5, .5),
                                        colorspace=fitz.csGRAY, alpha=False)
                ink = (np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width) < 175).astype(np.uint8)
                code, score, margin = classify(ink, tuple(range(0xE4E5, 0xE4EB)))
                matches.append(code == 0xE4E6 and score >= .80 and margin >= .16 if eighth else
                               code == 0xE4E5 and score >= .72 and margin >= .10)
        if all(matches):
            result.append({'string': 0, 'fret': None, 'bbox': list(box), 'x': (box.x0+box.x1)/2,
                           'rest': 8 if eighth else 4, 'outline': True})
    return result

def outlined_quarter_rests(page, staff, drawings):
    return [t for t in outlined_rests(page, staff, drawings) if t['rest'] == 4]


def dot_count(ink, x, y0, y1, gap, right=1.2):
    a,b = max(0,round(x+gap*.12)), min(ink.shape[1],round(x+gap*right))
    top,bottom = max(0,round(y0)), min(ink.shape[0],round(y1))
    cut=ink[top:bottom,a:b]
    if not cut.size: return 0
    _,_,stats,_=cv2.connectedComponentsWithStats(cut,8)
    dots=[]
    for px,py,w,h,area in stats[1:]:
        if px == 0 or py == 0 or px+w >= cut.shape[1] or py+h >= cut.shape[0]: continue
        if gap*.1<=w<=gap*.36 and gap*.1<=h<=gap*.36 and .65<=w/h<=1.5 and area>=w*h*.45:
            dots.append((a+px+w/2,top+py+h/2))
    # Multiple dots must be on the same horizontal line, not unrelated dust.
    return int(min(3,max((sum(abs(y-yy)<gap*.2 for _,yy in dots) for _,y in dots),default=0)))

def rest_events(ink, rows, gap, left, right):
    top=max(0,round(rows[0]-gap*2.5)); bottom=min(ink.shape[0],round(rows[-1]+gap*4))
    cut=ink[top:bottom,left:right].copy()
    horizontal=cv2.morphologyEx(cut,cv2.MORPH_OPEN,np.ones((1,max(12,round(gap*2.1))),np.uint8))
    clean=cv2.subtract(cut,horizontal)
    clean=cv2.morphologyEx(clean,cv2.MORPH_CLOSE,np.ones((2,1),np.uint8))
    _,labels,stats,_=cv2.connectedComponentsWithStats(clean,8)
    events=[]; codes=tuple(range(0xE4E5,0xE4EB))
    for label,(x,y,w,h,area) in enumerate(stats[1:],1):
        if not gap*.25<w<gap*1.8 or not gap*1.1<h<gap*4.7 or area<gap*gap*.12: continue
        mask=(labels[y:y+h,x:x+w]==label).astype(np.uint8)
        code,score,margin=classify(mask,codes)
        simple_eighth = code == 0xE4E6 and gap*1.2 < h < gap*2.2 and gap*.65 < w < gap*1.4
        if score < (.60 if simple_eighth else .62) or (not simple_eighth and margin < .065): continue
        cx=left+x+w/2; cy=top+y+h/2
        if not rows[0]-gap*.7 < cy < rows[-1]+gap*1.4: continue
        dots=dot_count(ink,left+x+w*.8,cy-gap*.65,cy+gap*.65,gap)
        if code==0xE4E5 and not dots and score>.83:
            # The quarter-rest dot sits in the space above its centre.
            dots=dot_count(ink,cx,cy-gap*.86,cy-gap*.20,gap,right=1.02)
        denominator=4*2**(code-0xE4E5)
        events.append({'x':cx,'y':cy,'denominator':denominator,'dots':dots,'dotted':dots>0,'duration':4/denominator*(2-2.0**(-dots)),'notes':[],'rest':True,'score':score})
    return events
