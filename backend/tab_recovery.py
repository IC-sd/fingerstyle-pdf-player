"""Recover crowded TAB symbols from the original staff and hanging stems."""
from copy import deepcopy
import re

import cv2
import numpy as np


def _crosses(ink, rows, gap, left, right):
    """Look for both arms of a body hit across all five inter-string gaps."""
    bands = []
    for y in rows[:-1]:
        stripe = ink[round(y+.22*gap):round(y+.77*gap),left:right]
        if not stripe.size:
            return []
        bands.append([left+x+w/2 for x,_,w,h,_ in cv2.connectedComponentsWithStats(stripe,8)[2][1:]
                      if h>=.44*gap and .24*gap<w<.69*gap])
    return [x for x in bands[2] if all(any(abs(z-x-offset*gap)<.14*gap for z in band)
            for band, spread in zip(bands, (.71,.35,0,.35,.71)) for offset in (-spread,spread))]


def body_hits(ink, rows, gap, left, right, events, meter):
    """Read a percussive break without turning six-line Xs into pitched notes.

    A large X has no stem. Require a complete grid calibrated by the printed
    rests and flagged strokes. The final unstemmed hit lasts to the barline.
    """
    if meter != [4,4] or gap<11 or len(events)<4 or any(not e['duration'] for e in events):
        return
    chords = [b for b in events if b['notes']]
    if not chords or any(len(b['notes'])<2 or not all(n.get('dead') for n in b['notes']) for b in chords):
        return
    marks = _crosses(ink,rows,gap,left,right)
    if len(marks)<2 or any(abs(x-b['x'])<gap for x in marks for b in events):
        return
    combined = sorted(events+[dict(x=x,notes=[],percussion='slap') for x in marks],key=lambda b:b['x'])
    samples = [(b['x']-a['x'])/(1 if a['duration']==.25 else 1.5) for a,b in zip(combined,combined[1:])
               if a.get('duration') in (.25,.5)]
    if len(samples)<4 or 'duration' in combined[-1]:
        return
    unit = float(np.median(samples))
    if not 1.25*gap < unit < 2.25*gap or any(abs(s-unit)>.11*unit for s in samples):
        return
    for a,b in zip(combined,combined[1:]):
        if 'duration' in a:
            continue
        width = (b['x']-a['x'])/unit
        if min(abs(width-1),abs(width-1.5))>.10:
            return
        a.update(duration=.25 if width<1.25 else .5,denominator=16 if width<1.25 else 8,dotted=False)
    last = 4-sum(e['duration'] for e in combined[:-1])
    if last not in (.5,1) or not 1.65*unit < right-combined[-1]['x'] < 2.65*unit:
        return
    combined[-1].update(duration=last,denominator=int(4/last),dotted=False)
    # Below a rest the asterisk is printed immediately beneath the staff.
    from tab_marks import right_hand_mark
    y = round(rows[-1]+.59*gap)
    cut = ink[y:round(rows[-1]+1.82*gap),left:right]
    if not cut.size:
        return
    _,labels,stats,_ = cv2.connectedComponentsWithStats(cut,8)
    taps = []
    for k,(x,z,w,h,_) in enumerate(stats[1:],1):
        if .55*gap<w<.9*gap and .56*gap<h<gap and right_hand_mark(labels[z:z+h,x:x+w]==k,gap)=='star':
            taps.extend(b for b in events if not b['notes'] and abs(b['x']-left-x-w/2)<.19*gap)
    if len(taps)<2:
        from tab_marks import read_right_hand
        read_right_hand(ink, rows, gap, left, right, events)
        if sum(b.get('percussion')=='tap' for b in events)<2:
            return
    for b in taps:
        b['percussion']='tap'
    events[:] = combined


def crowded_frets(ink, rows, gap, xs, tokens, unresolved, read_glyph):
    """Split only where the stem positions and a second digit crop agree."""
    def occupied(s,x):
        return any(n['string']==s and abs(n['x']-x)<.38*gap for n in tokens)

    def add(s,x,raw,fret,**flags):
        if not occupied(s,x):
            row = rows[s-1]
            tokens.append(dict(x=x,string=s,raw=raw,fret=fret,
                               bbox=[round(x-.27*gap),round(row-.4*gap),round(x+.27*gap),round(row+.4*gap)],**flags))

    for u in unresolved:
        s = u.get('string')
        if not s:
            continue
        row = rows[s-1]
        a,b,c,d = u['bbox']
        raw = u.get('raw','')
        stems = [x for x in xs if a-.12*gap<x<c+.12*gap]
        if not stems:
            continue
        x = stems[0]
        if re.fullmatch(r'x\d',raw) and len(stems)==2 and .92*gap<stems[1]-x<1.55*gap:
            reads = [read_glyph(ink[round(row-.42*gap):round(row+.43*gap),
                                    round(z-.3*gap):round(z+.30*gap)]) for z in stems]
            if all(label==ch and score>.65 for (label,score,_),ch in zip(reads,raw)):
                add(s,x,'x',0,dead=True)
                add(s,stems[1],raw[1],int(raw[1]))
        if re.fullmatch(r'\dx',raw) and len(stems)==1 and 1.35*gap<c-a<1.85*gap:
            from tab_marks import _slide_in
            label,score,_ = read_glyph(ink[round(row-.42*gap):round(row+.42*gap),round(x-.3*gap):round(x+.30*gap)])
            if label==raw[0] and score>.70 and _slide_in(ink[:,::-1],row,ink.shape[1]-x,gap):
                add(s,x,label,int(label),slideDown=True)
        # The closing > can meet a barline or be clipped out of the string
        # band. Verify the printed interval elsewhere and its own stem.
        clipped = re.fullmatch(r'(\d)<(\d\d)',raw)
        if clipped and len(stems)==1 and abs(x-a-.25*gap)<.17*gap:
            fret,touch = map(int,clipped.groups())
            intervals = [n['harmonic']['touch'] for n in tokens if n.get('harmonic',{}).get('type')=='artificial']
            if touch-fret in intervals:
                add(s,x,raw+'>',fret,harmonic=dict(type='artificial',touch=touch-fret))

        # Adjacent artificial harmonics can be printed with the > touching
        # the next digit. Split at each <, check the stated touch against
        # a separate harmonic, and re-read every fret at its own stem.
        chain = re.findall(r'([0-9])<([0-9]{2})',raw)
        if (len(chain)>=2 and len(chain)==len(stems) and len(raw)==4*len(chain)
                and abs(stems[0]-a-.25*gap)<.2*gap and abs(c-stems[-1]-2.25*gap)<.25*gap):
            intervals = {n['harmonic']['touch'] for n in tokens if n.get('harmonic',{}).get('type')=='artificial'}
            if len(intervals)!=1:
                continue
            interval = intervals.pop()
            frets=[]
            for center,(_,touch) in zip(stems,chain):
                desired = int(touch)-interval
                if not 0<=desired<=9 or occupied(s,center):
                    break
                votes=[read_glyph(ink[round(row-.42*gap):round(row+.42*gap),
                                      round(center-r*gap):round(center+r*gap)]) for r in (.20,.23,.26,.30)]
                if not any(label==str(int(desired)) and score>.70 for label,score,_ in votes):
                    break
                frets.append(int(desired))
            if len(frets)==len(chain):
                for center,fret,(_,touch) in zip(stems,frets,chain):
                    add(s,center,f'{fret}<{touch}>',fret,harmonic=dict(type='artificial',touch=interval))

        # Natural harmonics can share a joined ><. Both cropped numerals
        # are centered on separate stems and the outer brackets survive.
        if re.fullmatch(r'<\d',raw) and len(stems)==1 and abs(c-x-.25*gap)<.16*gap:
            for v in unresolved:
                if v.get('string')!=s or not re.fullmatch(r'\d>',v.get('raw','')):
                    continue
                z = next((t for t in xs if abs(t-v['bbox'][0]-.24*gap)<.17*gap),None)
                if z and 1.45*gap<z-x<2.2*gap and 0<v['bbox'][0]-c<1.6*gap:
                    for pos,ch in ((x,raw[1]),(z,v['raw'][0])):
                        if int(ch)>=3:
                            add(s,pos,'<'+ch+'>',int(ch),harmonic=dict(type='natural',touch=int(ch)))

    # A bar number, clef fragment or watermark joined to a chord's stem
    # can look like a wide single digit. Require a bare shaft in its place.
    for n in tokens[:]:
        a,b,c,d=n['bbox']
        wide = c-a>1.16*gap and any(u.get('bbox')==n['bbox'] for u in unresolved)
        narrow = (n['raw']=='1' and c-a<.26*gap and sum(abs(t['x']-n['x'])<.22*gap for t in tokens)>=4
                  and any(t['string']>n['string'] and abs(t['x']-n['x'])<.2*gap for t in tokens))
        if not (len(n['raw'])==1 and n['raw'].isdigit() and (wide or narrow)):
            continue
        for x in xs:
            if not a<x<c or not any(t['string']<n['string'] and abs(t['x']-x)<.3*gap for t in tokens):
                continue
            row=rows[n['string']-1]
            band=ink[round(row-.58*gap):round(row+.58*gap),round(x-.23*gap):round(x+.23*gap)]
            edge = max(2,len(band)//3)
            if (band.size and band.mean(axis=0).max()>(.76 if wide else .70) and np.median(band.sum(axis=1))<.18*gap
                    and (wide or max(band[:edge].sum(axis=1).max(),band[-edge:].sum(axis=1).max())<.16*gap)):
                tokens.remove(n)
                break


def _slide_label(letters, center, gap):
    # The separate s, italic l and period must line up above the slur.
    parts = [((x-center)/gap, y, w/gap, h/gap) for x,y,w,h in letters if abs(x-center)<gap*.75]
    return (any(-.48<x<.10 and .7<y<1.2 and .32<h<.53 for x,y,w,h in parts)
            and any(-.04<x<.44 and .78<y<1.26 and .53<h<.79 for x,y,w,h in parts)
            and any(.17<x<.65 and .54<y<.97 and h<.18 and w<.18 for x,y,w,h in parts))


def marked_graces(ink, rows, gap, events, marks, letters):
    from tab_marks import _parallel_slash, _slide_in
    from stem_frets import diagonal
    from continuations import compact_arc
    for i,(beat,main) in enumerate(zip(events,events[1:])):
        if beat['duration'] or not beat['notes'] or not main['duration']:
            continue
        if not .8*gap < main['x']-beat['x'] < 1.94*gap:
            continue
        note = min(beat['notes'],key=lambda n:n['string'])
        target = next((t for t in main['notes'] if t['string']==note['string'] and not t.get('dead')),None)
        if not target or target['fret']==note['fret'] or not note['raw'].isdigit():
            continue
        x,z = beat['x'],main['x']
        row = rows[note['string']-1]
        # A cut through the slur may include its tip in the small digit's
        # bounding box. Require the slash itself and the matching label.
        if (len(beat['notes'])==1 and _slide_label(letters,(x+z)/2,gap)
                and ((target['fret']-note['fret'])*diagonal(ink,x+.28*gap,z-.31*gap,row,gap)>0
                     or _parallel_slash(ink,row,gap,x,z,target['fret']-note['fret'],grace=True)
                     or (target['fret']>note['fret'] and _slide_in(ink,row,z,gap)))):
            beat.update(grace=True,denominator=16)
            note['slide']=True
        if (len(beat['notes'])==1 and i and not events[i-1]['duration'] and len(events[i-1]['notes'])==1
                and _slide_label(letters,x+.10*gap,gap)):
            first = events[i-1]['notes'][0]
            if (first['string']==note['string'] and first['fret']==target['fret']
                    and all(n['bbox'][3]-n['bbox'][1]<.78*gap for n in (first,note))
                    and (compact_arc(ink,first,z,row,gap,note['string']>=4)
                         or _bow(ink,row,gap,events[i-1]['x'],z,note['string']>=4))):
                for e in (events[i-1],beat):
                    e.update(grace=True,denominator=16)
                    e['notes'][0]['slide']=True
        if not any(x<a<z and code=='H' for a,code,_ in marks):
            continue
        if (len(beat['notes'])==1 and i+2<len(events) and note['bbox'][3]-note['bbox'][1]<.76*gap
                and any(z<a<events[i+2]['x'] and code=='P' for a,code,_ in marks)
                and any(n['string']==note['string'] and n['fret']==note['fret'] for n in events[i+2]['notes'])):
            beat.update(grace=True,denominator=16,hammerToNext=True)
            main['hammerToNext']=True
        # A quick barre hammer-on can release the other strings before the
        # main note. Only the top string is struck again on that beat.
        if (i==0 and len(beat['notes'])>=3 and note['string']==1 and target['fret']>note['fret']
                and all(n['raw'].isdigit() and n['bbox'][3]-n['bbox'][1]<.78*gap for n in beat['notes'])
                and compact_arc(ink,note,z,row,gap,False)):
            # A narrow gap at the upper-left of the bowl distinguishes
            # a small 5 from a 6 in a barred group. Require a matching 5
            # on each side and an open band below a solid horizontal cap.
            for n in beat['notes']:
                if n['fret']!=6 or not all(any(t['string']==s and t['fret']==5 for t in beat['notes'])
                                            for s in (n['string']-1,n['string']+1)):
                    continue
                a,b,c,d=n['bbox']
                mask=ink[b:d,a:c]
                edge=mask[:,:max(1,round(mask.shape[1]*.42))].any(axis=1)
                if (mask[:max(1,len(mask)//4)].sum(axis=1).max()>.28*gap
                        and (~edge[len(edge)//2:round(len(edge)*.81)]).sum()>=2):
                    n.update(raw='5',fret=5)
            beat.update(grace=True,denominator=16,hammerToNext=True)


def _bow(ink,row,gap,start,end,below):
    """Find the tips and curved centre, even where a string crosses the bow."""
    if not 1.16*gap<end-start<5.8*gap:
        return False
    direction = 1 if below else -1
    for low,high in ((.08,.60),(.53,1.18),(.56,1.48)):
        ys = np.rint(row+direction*np.arange(round(low*gap),round(high*gap))).astype(int)
        if ys.min()<0 or ys.max()>=len(ink):
            continue
        band = ink[ys,round(start+.10*gap):round(end-.10*gap)].copy()
        if band.shape[1]<9:
            continue
        band[band.mean(axis=1)>.82] = 0
        band[:,band.mean(axis=0)>.61] = 0
        if low>.5:
            band = cv2.morphologyEx(band,cv2.MORPH_CLOSE,np.ones((3,1),np.uint8))
        _,labels,stats,_ = cv2.connectedComponentsWithStats(band,8)
        for k,(x,y,w,h,_) in enumerate(stats[1:],1):
            if (w<max(.67*gap,band.shape[1]*.47) or h<.20*gap
                    or abs(x+w/2-band.shape[1]/2)>.43*gap):
                continue
            part=labels[y:y+h,x:x+w]==k
            path=(part.argmax(axis=0)+h-1-part[::-1].argmax(axis=0))*.5
            edge=max(1,w//10)
            tips=np.median(path[:edge]),np.median(path[-edge:])
            mid=np.median(path[w*2//5:w*3//5+1])
            if (mid-max(tips)>.125*gap and abs(tips[0]-tips[1])<.15*gap
                    and np.abs(np.diff(path)).max()<.20*gap and part.sum(axis=0).max()<.33*gap):
                return True
    return False


def _touch_arc(ink,row,gap,n,x,prev,events):
    """A short tie can sit directly on the closing angle of a repeated AH."""
    if (n.get('harmonic',{}).get('type')!='artificial' or len(prev['notes'])!=1
            or not 0<x-n['bbox'][2]<.27*gap or not 2.3*gap<x-prev['x']<3.35*gap):
        return False
    prior=max((b for b in events if b['x']<prev['x']),key=lambda b:b['x'],default=None)
    if not prior or not any(t['string']==n['string'] and t['raw']==n['raw'] for t in prior['notes']):
        return False
    # The dark crown sits above the bracket and both arms descend toward
    # the string. An ordinary closing angle has no ink in this upper band.
    cut=ink[round(row-.58*gap):round(row-.14*gap),round(x-.74*gap):round(x+.03*gap)]
    if cut.shape[1]<9 or not cut.any():
        return False
    active=np.flatnonzero(cut.any(axis=0))
    if len(active)<.44*gap:
        return False
    y=cut[:,active].argmax(axis=0)
    return (min(y[0],y[-1])-y.min()>=.10*gap and np.mean([y[0],y[-1]])-y.min()>=.15*gap and np.max(abs(np.diff(y)))<=.17*gap
            and .18*gap<np.median(active[y==y.min()])<.4*gap)


def _blank_beams(ink,rows,gap,left,right,events,unresolved,expected,rhythm_at):
    missing = expected-sum(b['duration'] for b in events)
    if missing not in (.25,.5) or len(events)<3:
        return
    band = ink[round(rows[-1]+gap*.56):round(rows[-1]+gap*2.8),left:right]
    if not band.size:
        return
    mask = cv2.morphologyEx(band,cv2.MORPH_OPEN,np.ones((round(1.45*gap),1),np.uint8))
    candidates = []
    for a,_,w,h,_ in cv2.connectedComponentsWithStats(mask,8)[2][1:]:
        x = left+a+(w-1)/2
        if w>.24*gap or any(abs(b['x']-x)<gap*.54 for b in events):
            continue
        if any(u.get('category')!='stem' and u['bbox'][0]-.18*gap<x<u['bbox'][2]+.18*gap for u in unresolved):
            continue
        rhythm = rhythm_at(ink,x,rows,gap)
        if not rhythm or rhythm['duration']!=missing:
            continue
        prev = max((b for b in events if b['x']<x and b['duration']),key=lambda b:b['x'],default=None)
        if not prev:
            continue
        notes=[]
        dead=False
        for n in prev['notes']:
            s=n['string']
            if n.get('slide') or not (_bow(ink,rows[s-1],gap,prev['x'],x,s>=4)
                                      or _touch_arc(ink,rows[s-1],gap,n,x,prev,events)):
                continue
            if n.get('dead'):
                dead=True
                continue
            y=rows[s-1]
            note=deepcopy(n)
            note.update(x=x,tie=True,inferredContinuation=True,bbox=[x-gap*.2,y-gap*.3,x+gap*.2,y+gap*.3],
                        linkEvidence=dict(state='inferred',detail='空符干与同弦延音弧相连'))
            notes.append(note)
        # A tied dead note has no pitch to sustain. Keep its time and any
        # independently marked drum hit, without another guitar attack.
        if notes or dead:
            candidates.append(dict(x=x,notes=notes,**rhythm))
    if len(candidates)==1:
        events.extend(candidates)


def recover_timed_symbols(ink,rows,gap,left,right,events,unresolved,expected,rhythm_at,read_glyph):
    if gap<11 or not events:
        return
    total = sum(e['duration'] for e in events)
    if total<expected and expected-total in (1,2):
        _ring_stubs(ink,rows,gap,left,right,events,expected,read_glyph)
    if total>expected and any(e.get('rest') for e in events):
        _cut_rests(ink,rows,gap,events,expected)
    if total==expected and any(not b['duration'] and not b.get('grace') for b in events):
        _sweeps(ink,rows,gap,events,unresolved,read_glyph)
    _blank_beams(ink,rows,gap,left,right,events,unresolved,expected,rhythm_at)


def _ring_stubs(ink,rows,gap,left,right,events,expected,read_glyph):
    """A single circled fret with a separated one-space stem is a half note."""
    y=rows[-1]
    top=round(y+1.18*gap)
    band=ink[top:round(y+2.94*gap),left:right]
    if not band.size:
        return
    angles=np.linspace(0,2*np.pi,64,endpoint=False)
    for a,b,w,h,_ in cv2.connectedComponentsWithStats(band,8)[2][1:]:
        if w>.23*gap or not .84*gap<h<1.24*gap or not 1.32*gap<top+b-y<1.74*gap:
            continue
        x=left+a+(w-1)/2
        existing=next((e for e in events if abs(e['x']-x)<.29*gap),None)
        if existing and (existing['duration']!=1 or len(existing['notes'])!=1):
            continue
        if sum(e['duration'] for e in events)+2-(1 if existing else 0)!=expected:
            continue
        for s,row in enumerate(rows,1):
            if row<gap or x<gap or x+gap>=ink.shape[1]:
                continue
            # Check a complete perimeter, separately in each quadrant.
            ring=np.array([ink[np.rint(row+gap*r*np.sin(angles)).astype(int),
                               np.rint(x+gap*r*np.cos(angles)).astype(int)] for r in (.49,.54,.59,.64)])
            if ring.any(axis=0).reshape(4,-1).mean(axis=1).min()<.88:
                continue
            bbox=[round(x-.25*gap),round(row-.4*gap),round(x+.25*gap),round(row+.4*gap)]
            l,t,r,z=bbox
            value,score,margin=read_glyph(ink[t:z,l:r])
            if not value.isdigit() or score<.76 or margin<.035:
                continue
            if existing:
                note=existing['notes'][0]
                if note['string']==s and note['raw']==value:
                    existing.update(duration=2,denominator=2,dotted=False,dots=0)
            else:
                held=dict(duration=2,denominator=2,dotted=False,x=x,
                          notes=[dict(string=s,x=x,bbox=bbox,raw=value,fret=int(value))])
                if s==1 and row>2.4*gap:
                    from tab_marks import letter
                    mark=ink[round(row-2.18*gap):round(row-.85*gap),round(x-.4*gap):round(x+.4*gap)]
                    yy,xx=np.nonzero(mark)
                    if len(yy):
                        glyph=mark[yy.min():yy.max()+1,xx.min():xx.max()+1]
                        h,w=glyph.shape
                        if (letter(glyph)=='T' or (.48*gap<w<.8*gap and .76*gap<h<1.15*gap
                                and glyph[:h//4].sum(axis=1).max()>.72*w
                                and glyph[:,w//3:2*w//3].any(axis=1).all()
                                and not glyph[h//3:3*h//4,:w//3].any()
                                and not glyph[h//3:3*h//4,-(w//3):].any())):
                            held['tapping']=True
                events.append(held)
            return


def _cut_rests(ink,rows,gap,events,expected):
    """Staff-line removal sometimes separates the top flag of a sixteenth rest."""
    eighths=[e for e in events if e.get('rest') and e['duration']==.5]
    if len(eighths)<2:
        return
    first=eighths[0]
    row=rows[2]
    y=round(row-.53*gap)
    band=ink[y:round(row+1.30*gap)]
    l,r=round(first['x']-.50*gap),round(first['x']+.46*gap)
    sample=band[:,l:r]
    # Two separate round lobes at the left and one descending diagonal.
    if sample.shape[0]<=round(.91*gap) or sample.shape[1]<9 or not all(sample[round(h*gap),:round(.65*gap)].sum()>.26*gap
                                     for h in (.24,.91)):
        return
    score=cv2.matchTemplate(band.astype(np.float32),sample.astype(np.float32),cv2.TM_CCOEFF_NORMED)[0]
    hits=[]
    for a in np.flatnonzero(score>.79):
        x=float(a)+first['x']-l
        if x<min(b['x'] for b in events)-gap or x>max(b['x'] for b in events)+gap:
            continue
        if any(abs(b['x']-x)<.84*gap and b not in eighths for b in events):
            continue
        if not hits or x-hits[-1]>.65*gap:
            hits.append(x)
    if (len(hits)<=len(eighths) or any(not any(abs(x-e['x'])<gap*.2 for x in hits) for e in eighths)
            or sum(e['duration'] for e in events)-.5*len(eighths)+.25*len(hits)!=expected):
        return
    events[:]=[e for e in events if e not in eighths]
    events.extend(dict(x=x,notes=[],rest=True,duration=.25,denominator=16,dotted=False) for x in hits)


def _sweeps(ink,rows,gap,events,unresolved,read_glyph):
    """Read an arrow and a wavy shaft before discarding a false shaft digit."""
    for chord in events[:]:
        if len(chord['notes'])<2 or not chord['duration'] or chord.get('grace'):
            continue
        top=rows[min(t['string'] for t in chord['notes'])-1]
        end=rows[max(t['string'] for t in chord['notes'])-1]
        if end-top<1.9*gap:
            continue
        x=float(np.median([n['x'] for n in chord['notes']]))
        for delta in (.94,1.24):
            center=x-delta*gap
            l,r=round(center-.29*gap),round(center+.29*gap)
            shaft=ink[round(top+.26*gap):round(end+.55*gap),l:r]
            head=ink[round(top-.68*gap):round(top+.23*gap),l:r]
            if (not shaft.size or not head.size or shaft.any(axis=1).mean()<.95
                    or head.sum(axis=1).max()<.37*gap or head.any(axis=1).mean()<.78):
                continue
            widths=shaft.sum(axis=1)
            if not .13*gap<np.median(widths)<.37*gap or np.ptp(widths[widths<.54*gap])<.07*gap:
                continue
            for event in events[:]:
                if (not event['duration'] and not event.get('grace') and abs(event['x']-center)<.24*gap
                        and all(t['bbox'][2]-t['bbox'][0]<.45*gap for t in event['notes'])):
                    events.remove(event)
            chord.update(stroke='down',arpeggio=True)
            # A leading 1 or 5 can also be merged with the adjacent fret.
            for note in chord['notes']:
                if (len(note['raw'])!=2 or not note['raw'].isdigit() or abs(note['bbox'][0]-center)>.31*gap
                        or abs(note['bbox'][2]-x-.26*gap)>.2*gap):
                    continue
                row=rows[note['string']-1]
                z=round(x-.29*gap)
                label,score,_=read_glyph(ink[round(row-.41*gap):round(row+.42*gap),z:round(x+.29*gap)])
                if label==note['raw'][1] and score>.72:
                    note.update(x=x,raw=label,fret=int(label))
                    note['bbox'][0]=z
            for u in unresolved:
                if (not re.fullmatch(r'1[12]\d',u['raw']) or abs(u['bbox'][0]-center)>.31*gap
                        or abs(u['bbox'][2]-x-.56*gap)>.15*gap or not u.get('string')
                        or any(n['string']==u['string'] for n in chord['notes'])):
                    continue
                value=u['raw'][1:]
                if int(value)<=24 and any(t['raw']==value for t in chord['notes']):
                    box=list(u['bbox'])
                    box[0]=round(x-.58*gap)
                    chord['notes'].append(dict(string=u['string'],raw=value,fret=int(value),x=x,bbox=box))
            break
