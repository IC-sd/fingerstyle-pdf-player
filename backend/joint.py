"""Align visible five-line rhythm with TAB positions. Ambiguity stays a draft."""
import cv2
import numpy as np
from symbols import dot_count, rest_events
from joint_rhythm import center, muted_heads, tied_groups


def standard_staff(ink, tab_rows, tab_gap, left, right):
    top = max(0, round(tab_rows[0] - tab_gap * 19))
    bottom = max(top, round(tab_rows[0] - tab_gap))
    cut = ink[top:bottom, left:right]
    if not cut.size: return None
    horizontal = cv2.morphologyEx(cut, cv2.MORPH_OPEN, np.ones((1, max(12, round(tab_gap*3))), np.uint8))
    ys = np.where(horizontal.sum(axis=1) > (right-left)*.5)[0]
    clusters=[]
    for y in ys:
        if not clusters or y-clusters[-1][-1]>2: clusters.append([int(y)])
        else: clusters[-1].append(int(y))
    centers=[top+sum(c)/len(c) for c in clusters]
    for start in range(len(centers)-5,-1,-1):
        rows=centers[start:start+5]; gaps=np.diff(rows); gap=float(gaps.mean())
        if tab_gap*.45<gap<tab_gap*1.3 and max(gaps)-min(gaps)<gap*.15:
            if start>0 and abs(centers[start-1]-(rows[0]-gap))<gap*.2: continue
            if start+5<len(centers) and abs(centers[start+5]-(rows[-1]+gap))<gap*.2: continue
            return rows,gap
    return None


def head_events(ink, rows, gap, left, right):
    top=max(0, round(rows[0]-gap*4)); bottom=min(ink.shape[0], round(rows[-1]+gap*3.5))
    cut=ink[top:bottom,left:right]
    # Solid heads survive erosion; thin staff lines, beams and stems do not.
    heads=cv2.morphologyEx(cut,cv2.MORPH_OPEN,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(max(3,round(gap*.65)),max(3,round(gap*.45)))))
    _,_,stats,_=cv2.connectedComponentsWithStats(heads,8)
    result=[]
    for px,py,w,h,area in stats[1:]:
        if not gap*.7<w<gap*1.8 or not gap*.4<h<gap*1.25 or area<gap*gap*.3: continue
        x,y=left+px+w/2,top+py+h/2
        # The stem may point up or down. Search beside the head, excluding it.
        stems=[]
        for direction in (-1,1):
            ya,yb=(max(0,round(y-gap*12)),round(y-gap*.5)) if direction<0 else (round(y+gap*.5),min(ink.shape[0],round(y+gap*12)))
            # Up stems attach on the right; down stems attach on the left.
            # The continuation between chord heads is not a second voice.
            xa,xb=(round(x+gap*.25),round(x+gap*.85)) if direction<0 else (round(x-gap*.85),round(x-gap*.25))
            for sx in range(max(0,xa),min(ink.shape[1],xb)+1):
                occupied=np.where(ink[ya:yb,sx])[0]; runs=[]
                for yy in occupied:
                    if not runs or yy-runs[-1][-1]>2: runs.append([int(yy)])
                    else: runs[-1].append(int(yy))
                for run in runs:
                    nearest=ya+(run[-1] if direction<0 else run[0])
                    if len(run)<gap*1.35 or abs(nearest-y)>gap*1.2: continue
                    end=ya+(run[0] if direction<0 else run[-1])
                    stems.append((len(run),sx,end,direction))
        if not stems: continue # Open/whole heads are deliberately not invented.
        _,sx,end,direction=max(stems)
        a=max(0,round(end-gap*.2 if direction<0 else end-gap*1.8)); b=min(ink.shape[0],round(end+gap*1.8 if direction<0 else end+gap*.2))
        bands=[]
        for yy in range(a,b):
            before=ink[yy,max(0,round(sx-gap*1.1)):max(0,sx-2)]
            after=ink[yy,min(ink.shape[1],sx+2):min(ink.shape[1],round(sx+gap*1.1))]
            if (before.size and before.mean()>.78) or (after.size and after.mean()>.78):
                if not bands or yy-bands[-1][-1]>2: bands.append([yy])
                else: bands[-1].append(yy)
        # A thin staff line passing through a free flag is not a second beam.
        beams=sum(1 for band in bands if len(band) >= gap*.24
                  or (abs(np.mean(band)-end) < gap*.65 and
                      min(abs(np.mean(band)-row) for row in rows) > .18*gap))
        # A free eighth flag curves away from the stem and has no long beam.
        flag=ink[a:b,min(ink.shape[1],sx+2):min(ink.shape[1],round(sx+gap*1.1))]
        if beams==0 and flag.size and flag.sum()>gap*gap*.35 and np.any(flag[:,:max(1,round(gap*.35))],axis=1).mean()>.35: beams=1
        if beams>4: continue
        dots=dot_count(ink,x+w/2,y-gap*.65,y+gap*.65,gap)
        denominator=4*2**beams
        result.append({'x':float(x),'y':float(y),'direction':direction,'denominator':denominator,'dots':dots,'dotted':dots>0,'duration':4/denominator*(2-2.0**(-dots))})
    return result


def align_events(heads, rests, groups, gap, tolerance=1.2):
    """Split explicit opposite stems only when heads map one-to-one to TAB."""
    events=list(rests)
    issues=[]
    mappings=[]
    for group in groups:
        x=sum(n['x'] for n in group)/len(group)
        aligned=[h for h in heads if abs(h['x']-x)<gap*tolerance]
        mappings.append((x,group,aligned))
    split=any(len(group)==len(heads)>1 and len({h['direction'] for h in heads})==2 and len({(h['denominator'],h['dots']) for h in heads})>1 for _,group,heads in mappings)
    if split:
        voices=[[],[]]
        for x,group,aligned in mappings:
            # String order corresponds to pitch order for ordinary six-string
            # tuning. Unmatched or harmonic heads remain an unresolved beat.
            if len(group)!=len(aligned) or any(n.get('harmonic') for n in group):
                issues.append('独立声部与六线谱音符对应不明确，请核对')
                voices[0].append({'x':x,'denominator':4,'duration':0,'dotted':False,'notes':group}); continue
            pairs=list(zip(sorted(group,key=lambda n:n['string']),sorted(aligned,key=lambda h:h['y'])))
            for direction,index in ((-1,0),(1,1)):
                chosen=[(n,h) for n,h in pairs if h['direction']==direction]
                if not chosen: continue
                rhythms={(h['denominator'],h['dots']) for _,h in chosen}
                if len(rhythms)!=1:
                    issues.append('同一声部出现不同时值，请核对'); rhythm={'denominator':4,'duration':0,'dotted':False}
                else: rhythm=chosen[0][1]
                voices[index].append({**rhythm,'x':x,'notes':[n for n,_ in chosen]})
        # A rest between independently stemmed notes belongs to the nearest
        # vertical voice lane; missing rests are never filled from spacing.
        up=[h['y'] for h in heads if h['direction']==-1]; down=[h['y'] for h in heads if h['direction']==1]
        midpoint=(sum(up)/len(up)+sum(down)/len(down))/2 if up and down else 0
        for rest in rests: voices[0 if rest['y']<midpoint else 1].append(rest)
        return [sorted(v,key=lambda e:e['x']) for v in voices],issues
    for x,group,aligned in mappings:
        rhythms={(h['denominator'],h['dots']) for h in aligned}
        if len(rhythms)!=1:
            issues.append('五线谱与六线谱的节奏对应不明确，请核对声部和时值')
            events.append({'x':x,'denominator':4,'duration':0,'dotted':False,'notes':group})
        else:
            events.append({**aligned[0],'x':x,'notes':group})
    return [sorted(events,key=lambda e:e['x'])],issues


def joint_events(ink, standard, groups, left, right, unresolved=()):
    rows,gap=standard
    heads = head_events(ink, rows, gap, left, right)
    rests = rest_events(ink, rows, gap, left, right)
    # Preserve genuine independent voices. Accidentals to the left of a
    # chord can resemble a quarter rest or an extra head at this resolution.
    voices, issues = align_events(heads, rests, groups, gap, .6)
    if len(voices) > 1:
        return voices, issues
    rests = [r for r in rests if r['denominator'] != 4 or not any(
        .55*gap < center(g)-r['x'] < 1.85*gap for g in groups)]
    groups = tied_groups(ink, heads, groups, rests, gap, unresolved)
    heads.extend(muted_heads(ink, rows, gap, groups, heads, left, right))
    return align_events(heads, rests, groups, gap, .6)
