"""Use PDF-to-GP5's printed stem/beam reader on our located source staves."""
from types import SimpleNamespace
from copy import deepcopy
import cv2
import fitz
import numpy as np
from upstream_rhythm import _rhythm, _rings, read_rhythm, RhythmMark, Char, HALF_RING
from continuations import continuation_events


def image_marks(ink, rows, gap, left, right, extra_rings=()):
    group = [(y, 0, 0, left, right) for y in rows]
    stems, shapes, flags = _rhythm(ink.astype(bool), [group], gap, 1.0)
    horizontal=cv2.morphologyEx(ink,cv2.MORPH_OPEN,np.ones((1,max(12,round(gap*3))),np.uint8))
    glyph=(ink & ~horizontal).astype(bool)
    rings=_rings(glyph,ink.astype(bool),[group],gap,1.0)
    # Exact vector outlines include the whole oval; a raster contour hole
    # can be shortened where it touches an enclosed fret digit.
    rings=[*extra_rings,*[r for r in rings if not any(abs(r.xc-other.xc)<gap*.4 for other in extra_rings)]]
    page = SimpleNamespace(segments=stems, curves=shapes, chars=[*flags,*rings])
    marks=read_rhythm(page, rows[0], rows[-1], left, right, gap)
    for ring in rings:
        # A closed oval without a stem is a whole note in stemmed TAB.
        # Require the positive printed outline, not a gap in the meter; a
        # partial/uncertain contour cannot create a mark. The caller also
        # requires agreement at both render sizes before adopting any value.
        nearby=[stem for stem in stems
                if ring.x0-gap*.3 <= (stem.x0+stem.x1)/2 <= ring.x1+gap*.3
                and (rows[-1] < stem.top < rows[-1]+gap*4
                     and stem.top <= max(rows[-1],ring.bottom)+gap*.7
                     and stem.bottom > max(rows[-1],ring.bottom)+gap*.4
                     or rows[0]-gap*4 < stem.bottom < rows[0]
                     and stem.bottom >= min(rows[0],ring.top)-gap*.7
                     and stem.top < min(rows[0],ring.top)-gap*.4)]
        if not nearby and not any(mark.units and abs(mark.x-ring.xc)<gap*.6 for mark in marks):
            marks.append(RhythmMark(ring.xc,32))
    return sorted(marks,key=lambda mark:mark.x)


def vector_rings(page, geometry, cache):
    """Exact closed four-Bezier ovals survive raster line-removal aliasing.

    This only supplements the same outline symbol used by PDF-to-GP5. A
    filled music glyph, two parentheses or an open tie cannot qualify.
    """
    if 'outline-rings' not in cache:
        cache['outline-rings']=[d for d in page.get_drawings()
                                if d['type']=='s' and d.get('fill') is None
                                and len(d['items'])==4 and all(i[0]=='c' for i in d['items'])]
    lines=geometry['lines'];gap=(lines[-1]-lines[0])/5;result=[]
    for drawing in cache['outline-rings']:
        box=drawing['rect'];items=drawing['items']
        if not (geometry['left'] < box.x0 < box.x1 < geometry['right']
                and lines[0]-gap*2 < box.y0 < box.y1 < lines[-1]+gap*2
                and gap*1.05 < box.width < gap*3
                and gap*1.05 < box.height < gap*8):continue
        if any(abs(item[-1].x-items[(i+1)%4][1].x)>gap*.05
               or abs(item[-1].y-items[(i+1)%4][1].y)>gap*.05 for i,item in enumerate(items)):continue
        cx,cy=(box.x0+box.x1)/2,(box.y0+box.y1)/2
        extrema=[(cx,box.y0),(box.x1,cy),(cx,box.y1),(box.x0,cy)]
        if not all(any(abs(item[1].x-x)<gap*.08 and abs(item[1].y-y)<gap*.08 for item in items)for x,y in extrema):continue
        result.append(Char(HALF_RING,box.x0,box.x1,box.y0,box.y1))
    return result


def mark_value(mark):
    if not mark.units: return None
    for denominator in (1, 2, 4, 8, 16, 32, 64):
        for dots in (0, 1, 2, 3):
            duration = 4 / denominator * (2 - 2 ** -dots)
            if abs(duration - mark.units / 8) < 1e-6:
                return {'denominator': denominator, 'dots': dots, 'dotted': dots > 0,
                        'duration': duration * (2/3 if mark.tuplet else 1),
                        **({'tuplet': [3, 2]} if mark.tuplet else {})}
    return None


def lookup(marks, x, gap, rest=False):
    candidates = sorted((abs(mark.x-x), i, mark) for i, mark in enumerate(marks)
                        if mark.is_rest == rest and abs(mark.x-x) < gap * .8 and mark_value(mark))
    if not candidates or len(candidates) > 1 and candidates[1][0] - candidates[0][0] < gap * .1: return None
    return mark_value(candidates[0][2])


def bracketed_triplets(beats, spans, drawings, bottom, gap):
    """Match a 3 and both bracket ends to three equal units, possibly grouped."""
    labels = [((s['bbox'][0] + s['bbox'][2])/2, (s['bbox'][1] + s['bbox'][3])/2)
              for s in spans if s['text'].strip() in ('3', '\ue883')]
    if not labels:
        return
    ends = []
    for drawing in drawings:
        for item in drawing['items']:
            if item[0] != 'l':
                continue
            a, z = item[1:3]
            if (abs(a.x-z.x) < gap*.08 and .25*gap < abs(a.y-z.y) < .85*gap
                    and 2.6*gap < max(a.y,z.y)-bottom < 4.8*gap):
                ends.append((a.x, max(a.y,z.y)))
    # A long and a short note can fill three sixteenth-note units.
    for a,b in zip(beats,beats[1:]):
        if ({a['duration'],b['duration']} != {.25,.5}
                or any(t.get('tuplet') or t.get('grace') or t.get('dotted') for t in (a,b))):
            continue
        if any(abs(x-(a['x']+b['x'])/2) < gap*.2
               and all(any(abs(ex-t['x']) < gap*.22 and abs(ey-y) < gap*.48
                           for ex,ey in ends) for t in (a,b)) for x,y in labels):
            for beat in (a,b):
                beat.update(tuplet=[3,2],duration=beat['duration']*2/3)
    for first, middle, last in zip(beats, beats[1:], beats[2:]):
        group = (first, middle, last)
        if (not all(b['duration'] > 0 and not b.get('tuplet') and not b.get('grace') for b in group)
                or len({b['duration'] for b in group}) != 1):
            continue
        mid = (first['x'] + last['x']) / 2
        if not any(abs(x-mid) < gap*.38 and abs(x-middle['x']) < gap*.5
                   and all(any(abs(ex-b['x']) < gap*.3 and abs(ey-y) < gap*.5
                               for ex, ey in ends) for b in (first, last))
                   for x, y in labels):
            continue
        for beat in group:
            beat.update(tuplet=[3, 2], duration=beat['duration'] * 2/3)


def page_ink(page, scale, cache):
    if scale not in cache:
        pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale), colorspace=fitz.csGRAY, alpha=False)
        cache[scale]=np.frombuffer(pix.samples,np.uint8).reshape(pix.height,pix.width)
    key = ('ink', scale)
    if key not in cache:
        cache[key] = (cache[scale] < 175).astype(np.uint8)
    return cache[key]


def vector_continuations(page, measure, voice, marks, scale, gap, cache):
    """A printed empty stem plus a real same-string Bezier tie, above or below."""
    if 'tie-curves' not in cache:
        cache['tie-curves']=[item for drawing in page.get_drawings() for item in drawing['items'] if item[0]=='c']
    pdf_gap=gap/scale;rows=measure['staffGeometry']['lines'];output=[]
    for mark in sorted(marks,key=lambda m:m.x):
        x=float(mark.x/scale)
        if mark.is_rest or not mark_value(mark) or not measure['bbox'][0]<x<measure['bbox'][2]:continue
        if any(abs(b['x']-x)<pdf_gap*.65 for b in voice):continue
        if any(u.get('string') and u['bbox'][0]-pdf_gap*.3<x<u['bbox'][2]+pdf_gap*.3 for u in measure.get('unresolved',[])):continue
        # A held half note can put the next stem more than eight staff spaces
        # away. Keep the search inside this measure; actual Bezier endpoints
        # below, rather than a fixed column distance, establish the link.
        previous=max((b for b in [*voice,*output] if measure['bbox'][0]<b['x']<x),key=lambda b:b['x'],default=None)
        if not previous or not previous['notes']:continue
        notes=[]
        for note in previous['notes']:
            row=rows[note['string']-1]
            for _,a,c1,c2,z in cache['tie-curves']:
                if a.x>z.x:a,z,c1,c2=z,a,c2,c1
                if not (abs(a.x-note['bbox'][2])<pdf_gap and abs(z.x-x)<pdf_gap*1.3 and z.x-a.x>pdf_gap*.4):continue
                if abs(a.y-z.y)>pdf_gap*.3 or max(abs(a.y-row),abs(z.y-row))>pdf_gap*.8:continue
                bow1,bow2=c1.y-a.y,c2.y-z.y
                if bow1*bow2<=0 or min(abs(bow1),abs(bow2))<pdf_gap*.15 or max(abs(bow1),abs(bow2))>pdf_gap*2:continue
                notes.append({**note,'tie':True,'inferredContinuation':True,'bbox':[x-pdf_gap*.2,row-pdf_gap*.3,x+pdf_gap*.2,row+pdf_gap*.3],
                              'linkEvidence':{'state':'inferred','detail':'原谱独立符干及同弦 Bezier 延音弧'}})
                break
        if notes:output.append({**mark_value(mark),'x':x,'notes':notes,'offset':0,'hammerToNext':False})
    return output


def tied_half_stub(a, z, rows, curves):
    """A GP hidden half-note has a one-space stub at the common stem end.

    Unlike a visible half note it need not have a printed fret or oval. The
    incoming curved tie is required: an isolated tick or a short book-style
    quarter stem is not enough to establish this duration.
    """
    gap=(rows[-1]-rows[0])/5
    if abs(a.x-z.x)>gap*.04:return False
    low,high=sorted((a.y,z.y));x=(a.x+z.x)/2
    if low>rows[-1]:start,end=low-rows[-1],high-rows[-1]
    elif high<rows[0]:start,end=rows[0]-high,rows[0]-low
    else:return False
    if not (1.25*gap<=start<=1.75*gap and .75*gap<=high-low<=1.25*gap
            and 2.25*gap<=end<=2.75*gap):return False
    for item in curves:
        if item[0]!='c':continue
        _,begin,c1,c2,finish=item
        if begin.x>finish.x:begin,finish,c1,c2=finish,begin,c2,c1
        if not (.25*gap<=x-finish.x<=1.4*gap and finish.x-begin.x>.4*gap):continue
        if abs(begin.y-finish.y)>gap*.3:continue
        if min(abs(finish.y-row) for row in rows)>gap*.45:continue
        bow1,bow2=c1.y-begin.y,c2.y-finish.y
        if bow1*bow2>0 and min(abs(bow1),abs(bow2))>=gap*.15 and max(abs(bow1),abs(bow2))<=gap*2:return True
    return False


def proposals(page, measure, cache, prefer_beams=False):
    geometry = measure.get('staffGeometry')
    if not geometry: return []
    base=min(3, 3000/page.rect.width, (16_000_000/(page.rect.width*page.rect.height))**.5)
    result=[]
    for scale in [base, min(base*4/3, 4000/page.rect.width)]:
        ink=page_ink(page,scale,cache)
        rows=[y*scale for y in geometry['lines']];gap=(rows[-1]-rows[0])/5
        left,right=round(geometry['left']*scale),round(geometry['right']*scale)
        key=('printed-rhythm',scale,tuple(rows),left,right)
        if key not in cache:
            # All searches are confined to 4.5 spaces on either side. Keep
            # extra margin for the morphology kernels and preserve x values.
            y0 = max(0, int(rows[0] - 6*gap))
            y1 = min(len(ink), round(rows[-1] + 6*gap) + 1)
            rings=[Char(r.text,r.x0*scale,r.x1*scale,r.top*scale-y0,r.bottom*scale-y0)
                   for r in vector_rings(page,geometry,cache)] if measure.get('source')=='vector' else []
            cache[key]=image_marks(ink[y0:y1], [y-y0 for y in rows], gap, left, right, rings)
        marks=cache[key]
        if measure.get('source')=='vector':
            # Vector PDFs retain exact strokes even when a raster render loses
            # a one-pixel stem. Supplement only missing printed stem positions.
            from recognizer import rhythm_for, spans_of
            vector_key=('vector-rhythm',tuple(geometry['lines']))
            if vector_key not in cache:
                if 'vector-page' not in cache:
                    cache['vector-page'] = page.get_drawings(), spans_of(page)
                drawings, spans = cache['vector-page']
                values=[]
                curves=[item for drawing in drawings for item in drawing['items'] if item[0]=='c']
                staff={'ys':geometry['lines'],'gap':gap/scale}
                for drawing in drawings:
                    for item in drawing['items']:
                        if item[0]=='re' and drawing.get('fill') is not None:
                            rect = item[1]
                            if not .02*staff['gap'] < rect.width < .15*staff['gap']:continue
                            x = (rect.x0+rect.x1)/2
                            a,z = fitz.Point(x,rect.y0),fitz.Point(x,rect.y1)
                        elif item[0]=='l':
                            a,z=item[1:3]
                        else:continue
                        if abs(a.x-z.x)>staff['gap']*.04 or max(a.y,z.y)<geometry['lines'][-1]+staff['gap']*.6:continue
                        if min(a.y,z.y)<geometry['lines'][0]-staff['gap'] or min(a.y,z.y)>geometry['lines'][-1]+staff['gap']*1.8:continue
                        value,_=rhythm_for(a.x,staff,drawings,spans)
                        if tied_half_stub(a,z,geometry['lines'],curves):
                            value={'duration':2,'denominator':2,'dotted':False,'tiedHalfStub':True}
                        elif (item[0]=='l' and abs(a.x-z.x)<.03*staff['gap']
                              and 1.38 < (min(a.y,z.y)-geometry['lines'][-1])/staff['gap'] < 1.65
                              and 2.3 < (max(a.y,z.y)-geometry['lines'][-1])/staff['gap'] < 2.6
                              and any(abs(r.xc-a.x) < staff['gap']*.2 for r in vector_rings(page,geometry,cache))):
                            value={'duration':2,'denominator':2,'dotted':False,'ringStub':True}
                        elif (item[0]=='re' and 1.5 < (min(a.y,z.y)-geometry['lines'][-1])/staff['gap'] < 1.8
                              and 2.3 < (max(a.y,z.y)-geometry['lines'][-1])/staff['gap'] < 2.6):
                            value={'duration':2,'denominator':2,'dotted':False}
                        if value and not any(abs(x-a.x)<staff['gap']*.3 for x,_ in values):values.append((a.x,value))
                cache[vector_key]=values
            marks=list(marks)
            for x,value in cache[vector_key]:
                if value.get('tiedHalfStub') or value.get('ringStub') or (prefer_beams and value['denominator'] >= 8):
                    # Exact geometry resolves a short stub that raster's
                    # hanging-stem classifier can discard or call a quarter.
                    marks=[m for m in marks if abs(m.x-x*scale)>=gap*.65]
                if not any(abs(m.x-x*scale)<gap*.65 for m in marks):marks.append(RhythmMark(x*scale,value['duration']*8))
        voices=[]
        source_voices=deepcopy([measure['beats'],*measure.get('voices',[])])
        if len(source_voices)==1:
            voice=source_voices[0]
            if measure.get('source')=='vector':
                voice.extend(vector_continuations(page,measure,voice,marks,scale,gap,cache))
                voice.sort(key=lambda b:b['x'])
            events=[{**b,'x':b['x']*scale,'notes':[{**n,'bbox':[a*scale for a in n['bbox']]} for n in b['notes']]} for b in voice]
            unknown=[{**u,'bbox':[v*scale for v in u['bbox']]} for u in measure.get('unresolved',[]) if u.get('string')]
            extra=continuation_events(ink,rows,gap,round(measure['bbox'][0]*scale),round(measure['bbox'][2]*scale),events,
                lambda _ink,x,_rows,_gap:lookup(marks,x,gap),unknown,max_tie_width=5)
            for event in extra:
                voice.append({**event,'x':event['x']/scale,'notes':[{**n,'bbox':[a/scale for a in n['bbox']]} for n in event['notes']],
                              'offset':0,'hammerToNext':False})
            voice.sort(key=lambda b:b['x'])
        for voice in source_voices:
            beats=[]
            for beat in voice:
                if beat.get('grace'): value={k:beat[k] for k in ('duration','denominator','dots','dotted','grace') if k in beat}
                else: value=lookup(marks,beat['x']*scale,gap,rest=not beat['notes'])
                if not value and beat['duration']>0:
                    value={k:beat[k] for k in ('duration','denominator','dots','dotted','tuplet') if k in beat}
                    value['rhythmOrigin']='existing-read'
                if not value:break
                updated={**beat,**value}
                if 'tuplet' not in value:updated.pop('tuplet',None)
                beats.append(updated)
            if len(beats)!=len(voice):break
            if measure.get('source') == 'vector':
                drawings, spans = cache['vector-page']
                bracketed_triplets(beats, spans, drawings, geometry['lines'][-1], gap/scale)
            voices.append(beats)
        if len(voices)==1+len(measure.get('voices',[])):result.append((scale,voices))
    return result


def printed_pickup(page, measures, cache):
    """An incomplete opening followed by printed bar numbers 1 and 2."""
    if len(measures) < 3 or page.number != 0: return
    first, second, third = measures[:3]
    if (first.get('index') != 0 or first.get('confirmed') or first.get('pickup')
            or first.get('source') != 'optical' or first.get('voices')
            or any(m.get('staff') != first.get('staff') for m in (second, third))): return
    beats = first['beats']
    total = sum(b['duration'] for b in beats)
    if (not 0 < total < first['meter'][0]*4/first['meter'][1]
            or any(not b.get('grace') and b['duration'] <= 0 for b in beats)
            or any(u.get('string') for u in first.get('unresolved', []))): return
    from optical import read_glyph
    geometry = first['staffGeometry']
    gap = (geometry['lines'][-1]-geometry['lines'][0])/5
    base = min(3, 3000/page.rect.width, (16_000_000/(page.rect.width*page.rect.height))**.5)
    for scale in (base, min(base*4/3, 4000/page.rect.width)):
        ink = page_ink(page, scale, cache)
        y, g = round(geometry['lines'][0]*scale), gap*scale
        for measure, number in zip((first, second, third), (None, '1', '2')):
            x, half = round(measure['bbox'][0]*scale), round(g*.75)
            cut = ink[max(0,y-round(g*1.5)):max(0,y-round(g*.12)), max(0,x-half):x+half]
            if not cut.size: return
            _, labels, stats, _ = cv2.connectedComponentsWithStats(cut, 8)
            glyphs = [(i,a,b,w,h) for i,(a,b,w,h,_) in enumerate(stats[1:],1)
                      if .4*g <= h <= g and .1*g <= w <= .85*g and abs(a+w/2-half) < .35*g]
            if number is None:
                if glyphs: return
                continue
            if len(glyphs) != 1: return
            i,a,b,w,h = glyphs[0]
            char, confidence, margin = read_glyph((labels[b:b+h,a:a+w] == i).astype(np.uint8))
            if char != number or confidence < .75 or margin < .07: return
    first['pickup'] = True
    first['issues'] = [issue for issue in first['issues'] if '时值合计' not in issue]
    first.setdefault('evidence', {})['rhythm'] = {'state':'inferred','detail':'起始小节不足整拍，随后两条小节线标有 1、2，按弱起时值播放'}


def recover_page(page, measures, cache=None):
    cache=cache if cache is not None else {}
    printed_pickup(page, measures, cache)
    for measure in measures:
        expected=measure['meter'][0]*4/measure['meter'][1]
        voices=[measure['beats'],*measure.get('voices',[])]
        complete=lambda voice: all(b['duration']>0 or b.get('grace') for b in voice) and abs(sum(b['duration'] for b in voice)-expected)<1e-5
        if measure.get('confirmed') or not voices[0] or measure.get('pickup') or all(complete(v) for v in voices):continue
        def signature(voices):
            return [[(b['duration'], b['denominator'], b.get('dots',int(b.get('dotted',False))),b.get('tuplet'),
                      [(n['string'],n['fret'],bool(n.get('tie'))) for n in b['notes']]) for b in v] for v in voices]
        # Raster marks include dots and tie stubs that a plain vector beam
        # cannot express. Only replace them if the first reading is unusable.
        for prefer_beams in ((False, True) if measure.get('source') == 'vector' else (False,)):
            candidates = proposals(page, measure, cache, prefer_beams)
            if (len(candidates) == 2 and signature(candidates[0][1]) == signature(candidates[1][1])
                    and all(complete(v) for v in candidates[0][1])):
                rhythms = candidates[0][1]
                break
        else:
            continue
        before=[[b['duration'] for b in v] for v in voices]
        for voice,new_voice in zip(voices,rhythms):
            voice[:]=new_voice
            offset=0
            for beat in voice:
                beat['offset']=offset
                beat['rhythmEvidence']={'state':'inferred','detail':'PDF-to-GP5 符干/符梁读取在两种渲染尺寸下吻合'}
                offset+=beat['duration']
        measure['rhythmRecovery']={'method':'printed-geometry','upstream':'PDF-to-GP5@260f8a4','scales':[s for s,_ in candidates],'before':before}
        measure['issues']=list(dict.fromkeys(
            '按谱面轮廓恢复时值，请对照原谱核对' if s == '未找到可识别的节奏符干' else s
            for s in measure['issues'] if '时值合计' not in s and '符干/符梁' not in s))
        measure.setdefault('evidence',{})['rhythm']={'state':'inferred','detail':'按原谱符干与符梁恢复；两种尺寸读取一致，未按总拍数拉伸'}
