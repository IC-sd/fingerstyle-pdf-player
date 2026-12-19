"""Techniques and exceptional rhythms in vector TAB with outlined symbols."""
import re

from tuning import evidence
from vector_techniques import read_vector_techniques


def _center(span):
    a, b, c, d = span['bbox']
    return (a+c)/2, (b+d)/2


def _arpeggios(beats, drawings, rows, gap):
    # The wavy line is a column of overlapping, identical filled curls.
    curls = [d['rect'] for d in drawings if d.get('fill') is not None
             and .20*gap < d['rect'].width < .48*gap and .68*gap < d['rect'].height < gap
             and len(d['items']) >= 6 and all(item[0]=='c' for item in d['items'])]
    for beat in beats:
        strings = [n['string'] for n in beat['notes'] if not n.get('dead') and not n.get('tie')]
        if len(strings) < 2 or beat.get('stroke'):
            continue
        top, bottom = rows[min(strings)-1], rows[max(strings)-1]
        parts = sorted((r for r in curls if .76*gap < beat['x']-(r.x0+r.x1)/2 < 1.27*gap
                        and top-gap < r.y0 and r.y1 < bottom+gap), key=lambda r:r.y0)
        arrow = any(d.get('fill') is not None and .52*gap < r.width < .75*gap and 1.32*gap < r.height < 1.68*gap
                    and abs((r.x0+r.x1)/2 - (parts[0].x0+parts[0].x1)/2) < .12*gap
                    and abs(r.y0-top+.73*gap) < .14*gap for d in drawings for r in [d['rect']]) if parts else False
        if (len(parts) >= 3 and parts[0].y0 <= top+(.65*gap if arrow else 0) and parts[-1].y1 >= bottom
                and all(abs(a.x0-b.x0) < .07*gap and .50*gap < b.y0-a.y0 < .80*gap
                        for a,b in zip(parts,parts[1:]))):
            beat.update(stroke='down', arpeggio=True)


def _whole(beats, drawings, rows, gap, left, right):
    """GP omits the stem for a whole note, including after a small H/P."""
    if (len(beats) not in (1,2) or any(b['duration'] or not b['notes'] for b in beats)
            or not .6*gap < beats[0]['x']-left < 3.5*gap or right-beats[-1]['x'] < 12*gap):
        return False
    # Require a double/end bar and no quarter, half or beamed stems.
    rules = [d['rect'] for d in drawings if d.get('fill') is not None and d['rect'].width < .5*gap
             and abs(d['rect'].y0-rows[0]) < .1*gap and abs(d['rect'].y1-rows[-1]) < .1*gap
             and abs(d['rect'].x0-right) < .75*gap]
    if (len(rules)<2 or max(r.x0 for r in rules)-min(r.x0 for r in rules)<.2*gap
            or any(left < r.x0 < right and r.y1 > rows[-1]+gap*.6 and r.height > .42*gap
                   and r.width < .25*gap for r in (d['rect'] for d in drawings))):
        return False
    main = beats[-1]
    if len(beats)==2:
        grace = beats[0]
        if (not grace.get('hammerToNext') or len(grace['notes'])!=1 or len(main['notes'])!=1
                or not .8*gap < main['x']-grace['x'] < 2*gap):
            return False
        a,z = grace['notes'][0],main['notes'][0]
        if (a['string']!=z['string'] or a['fret']==z['fret']
                or a['bbox'][3]-a['bbox'][1] >= .9*(z['bbox'][3]-z['bbox'][1])):
            return False
        row = rows[a['string']-1]
        if not any(len(d['items'])==2 and d['items'][0][0]=='c'
                   and abs(d['rect'].x0-grace['x'])<gap*.2 and abs(d['rect'].x1-main['x'])<gap*.2
                   and row-2*gap<d['rect'].y0<row-.6*gap and abs(d['rect'].y1-row)<.5*gap for d in drawings):
            return False
        grace.update(grace=True, denominator=16, rhythmEvidence=evidence('inferred','小号品位、击勾弦标记和连接弧对应拍前装饰音'))
    elif not main.get('arpeggio') and not any(n.get('harmonic') for n in main['notes']):
        return False
    main.update(denominator=1, duration=4, rhythmEvidence=evidence('inferred','双小节线前只有一个无符干的主音或和弦，按全音符播放'))
    return True


def _quarter_triplet(beats, spans, bottom, gap):
    # Some engravers omit the bracket but center an italic 3 directly
    # below three equally spaced quarter stems. Ignore fingering numbers.
    if abs(sum(b['duration'] for b in beats)-5) > 1e-5:
        return False
    labels = [_center(s)[0] for s in spans if s['text'].strip()=='3' and s.get('flags',0)&2
              and 3.1*gap < _center(s)[1]-bottom < 4.2*gap]
    for a,b,c in zip(beats,beats[1:],beats[2:]):
        if (all(t['duration']==1 and t['denominator']==4 and t['notes'] and not t.get('tuplet')
                for t in (a,b,c)) and 1.5*gap < b['x']-a['x'] < 6*gap
                and abs(a['x']+c['x']-2*b['x']) < .15*gap and any(abs(x-b['x'])<gap*.15 for x in labels)):
            for beat in (a,b,c):
                beat.update(duration=2/3, tuplet=[3,2], rhythmEvidence=evidence('inferred','等距四分音符符干下方的斜体三连音数字'))
            return True
    return False


def _palm_mutes(beats, spans, drawings, rows, gap, bass_only):
    """A legend can restrict P.M. to the lowest bass. Preserve the treble in that case."""
    dashes = [d['rect'] for d in drawings if d.get('dashes') and d['dashes'].startswith('[ ')
              and len(d['items'])==1 and d['items'][0][0]=='l']
    for span in spans:
        x,y = _center(span)
        if span['text'].strip()!='P.M.' or not rows[0]-4*gap < y < rows[0]-.6*gap:
            continue
        shaft = next((r for r in dashes if abs(r.y0-y)<.12*gap and r.height<.05*gap
                      and 1.2*gap<r.x0-x<1.85*gap),None)
        if shaft and not any(abs(r.x0-shaft.x1)<.1*gap and r.width<.05*gap
                             and abs(r.y0-shaft.y0)<.1*gap and .2*gap<r.height<.6*gap for r in dashes):
            continue
        end = shaft.x1 if shaft else x+.22*gap
        for beat in beats:
            if not x-.22*gap <= beat['x'] <= end or beat.get('grace'):
                continue
            if not bass_only:
                if any(not n.get('dead') and not n.get('tie') for n in beat['notes']):
                    beat['palmMute'] = True
                continue
            bass = max(beat['notes'],key=lambda n:n['string'],default=None)
            if bass and bass['string']>=4 and not (bass.get('dead') or bass.get('harmonic') or bass.get('tie')):
                bass['palmMute'] = True


def _slide_chord(beats, drawings, rows, gap):
    """Each sliding voice requires its own diagonal, even under a shared arch."""
    lines = [(a,z) if a.x<z.x else (z,a) for d in drawings if len(d['items'])==1
             and d['items'][0][0]=='l' for _,a,z in d['items']
             if .45*gap<abs(a.y-z.y)<.85*gap and .55*gap<abs(a.x-z.x)<2*gap]
    changed = False
    for src,dst in zip(beats,beats[1:]):
        if not dst['duration'] or not .9*gap < dst['x']-src['x'] < 3*gap:
            continue
        pairs = []
        for n in src['notes']:
            t = next((t for t in dst['notes'] if n['string']==t['string'] and not t.get('dead')),None)
            if not t or n.get('dead') or n.get('tie'):
                continue
            y = rows[n['string']-1]
            if any(src['x']<a.x<z.x<dst['x'] and abs((a.y+z.y)/2-y)<.1*gap and
                   (a.y-z.y)*(t['fret']-n['fret'])>0 for a,z in lines):
                pairs.append((n,t))
        if not src['duration']:
            if (len(pairs)<2 or dst['x']-src['x']>2*gap or
                    max(n['bbox'][3]-n['bbox'][1] for n in src['notes']) >
                    .88*min(t['bbox'][3]-t['bbox'][1] for _,t in pairs)
                    or any(n.get('dead') or n.get('harmonic') for n in src['notes'])):
                continue
            src.update(grace=True,denominator=16,rhythmEvidence=evidence('inferred','小号和弦与多条同弦滑线相连'))
            changed = True
        for n,_ in pairs:
            n['slide']=True
    return changed


def _held_stems(beats, drawings, rows, gap):
    """Follow each consecutive blank quarter stem using the printed arc endpoints."""
    if len(beats)<2 or not all(b['duration'] for b in beats):
        return False
    missing = 4-sum(b['duration'] for b in beats)
    if missing not in (1,2,3):
        return False
    stubs = sorted({(r.x0+r.x1)/2 for d in drawings for r in [d['rect']] if d.get('fill') is not None
                    and 0<r.width<.12*gap and .82*gap<r.y0-rows[-1]<1.1*gap and 2.29*gap<r.y1-rows[-1]<2.52*gap
                    and beats[0]['x']<r.x0<beats[-1]['x'] and all(abs(b['x']-r.x0)>.6*gap for b in beats)})
    if len(stubs)!=missing:
        return False
    additions=[]
    for x in stubs:
        prev=max((b for b in beats+additions if b['x']<x),key=lambda b:b['x'])
        tied=[]
        for n in prev['notes']:
            if n.get('dead') or n.get('slide'):
                continue
            y=rows[n['string']-1]
            for d in drawings:
                if len(d['items'])!=2 or d['items'][0][0]!='c':
                    continue
                _,a,b,c,z=d['items'][0]
                if (abs(a.x-prev['x'])<.16*gap and abs(z.x-x)<.24*gap and abs(a.y-z.y)<.08*gap
                        and abs(a.y-y)<.38*gap and (b.y-a.y)*(c.y-z.y)>.15*gap**2):
                    tied.append(dict(n,tie=True,inferredContinuation=True,bbox=[x-.18*gap,y-.3*gap,x+.18*gap,y+.3*gap],
                                     linkEvidence=evidence('inferred','连续空符干两端的同弦延音弧')))
                    break
        if not tied:
            return False
        additions.append(dict(x=x,notes=tied,duration=1,denominator=4,dotted=False,hammerToNext=False,
                              rhythmEvidence=evidence('inferred','独立四分符干和延音弧')))
    beats.extend(additions)
    beats.sort(key=lambda b:b['x'])
    return True


def _rest_and_flag(beats, drawings, rows, gap, left):
    """A filled half rest, dotted quarter rest and independently flagged eighth."""
    if (len(beats)!=2 or beats[0]['notes'] or beats[0]['denominator']!=4
            or not beats[1]['notes'] or beats[1]['denominator']!=4):
        return False
    shapes=[d['rect'] for d in drawings if d.get('fill') is not None]
    rest=next((r for r in shapes if left<r.x0<beats[0]['x'] and .69*gap<r.width<.85*gap
               and .31*gap<r.height<.45*gap and abs(r.y1-rows[2])<.07*gap),None)
    if not rest or not any(.47*gap<r.x0-beats[0]['x']<.75*gap and .19*gap<r.height<.34*gap
                           and abs(r.width-r.height)<.05*gap and rows[1]<r.y0<rows[2] for r in shapes):
        return False
    if not any(abs(r.x0-beats[1]['x'])<.1*gap and .7*gap<r.width<.96*gap and 2.1*gap<r.height<2.4*gap
               and 2.5*gap<r.y1-rows[-1]<2.85*gap for r in shapes):
        return False
    beats[0].update(duration=1.5,dotted=True,dots=1)
    beats[1].update(duration=.5,denominator=8)
    beats.insert(0,dict(x=(rest.x0+rest.x1)/2,notes=[],duration=2,denominator=2,dotted=False,hammerToNext=False,
                        rhythmEvidence=evidence('inferred','谱线上方的实心二分休止符')))
    return True


def read_engraving(page, measures, staffs, drawings, spans):
    bass_only = any(s['text'].strip()=='P.M.' for s in spans) and re.search(
        r'P\.M\.表示根音闷音', re.sub(r'\s+', '', page.parent[0].get_text()))
    for index,staff in enumerate(staffs):
        rows,gap = staff['ys'],staff['gap']
        band = [d for d in drawings if rows[0]-4*gap < d['rect'].y0 and d['rect'].y1 < rows[-1]+4.5*gap]
        text = [s for s in spans if rows[0]-7.2*gap < _center(s)[1] < rows[-1]+4.5*gap]
        for m in (m for m in measures if m['staff']==index and not m.get('voices')):
            beats = m['beats']
            left,_,right,_ = m['bbox']
            _arpeggios(beats,band,rows,gap)
            if any(s['text'].strip() == 'P.M.' for s in text):
                _palm_mutes(beats,text,band,rows,gap,bass_only)
            # Tempo can be above the rehearsal label and outside the usual
            # header window. Require a printed quarter note beside the value.
            for s in text:
                match = re.fullmatch(r'\s*=\s*(\d{2,3})\s*',s['text'])
                x,y = _center(s)
                if (match and left<x<right and rows[0]-7.2*gap<y<rows[0]-4*gap
                        and 20<=int(match[1])<=300 and any(d.get('fill') is not None
                        and .25*gap<d['rect'].width<.7*gap and gap<d['rect'].height<1.8*gap
                        and 0<s['bbox'][0]-d['rect'].x1<gap and d['rect'].y0<y<d['rect'].y1 for d in drawings)):
                    m['tempo'] = int(match[1])
            if (not beats or m.get('unresolved') or m['meter']!=[4,4] or m.get('pickup')
                    or not (_slide_chord(beats,band,rows,gap) or _held_stems(beats,band,rows,gap)
                            or _rest_and_flag(beats,band,rows,gap,left) or _whole(beats,band,rows,gap,left,right)
                            or _quarter_triplet(beats,text,rows[-1],gap))):
                continue
            offset = 0
            for beat in beats:
                beat['offset'] = offset
                offset += beat['duration']
            m['issues'] = [s for s in m['issues'] if '时值合计' not in s and s!='未找到可识别的节奏符干']
            m['issues'].append('根据矢量谱面识别时值，请对照原谱核对')
            m['status'] = 'review'
        read_vector_techniques([m for m in measures if m['staff'] == index and not m.get('voices')],
                               text, band, rows, gap)
