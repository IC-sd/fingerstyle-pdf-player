"""Recover explicit navigation text, music marks and ending brackets."""
import re
import cv2
import numpy as np
import fitz
from symbols import classify


def apply_navigation(page, measures, spans):
    if not measures: return
    scale=min(3,2400/page.rect.width)
    pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),colorspace=fitz.csGRAY,alpha=False)
    gray=np.frombuffer(pix.samples,np.uint8).reshape(pix.height,pix.width)
    ink=(gray<190).astype(np.uint8)
    if not page.get_text().strip():
        from text_ocr import read_words
        spans = [*spans, *read_words(page)]
    staffs=sorted(set(m['staff'] for m in measures))
    for staff in staffs:
        bars=[m for m in measures if m['staff']==staff]
        gap=(bars[0]['bbox'][3]-bars[0]['bbox'][1])/11
        top=bars[0]['bbox'][1]+2*gap
        left,right=bars[0]['bbox'][0],bars[-1]['bbox'][2]
        for bar in bars:
            for edge,field,side in ((bar['bbox'][0],'repeatStart',1),(bar['bbox'][2],'repeatEnd',-1)):
                xa,xb=sorted((round((edge+side*gap*.15)*scale),round((edge+side*gap*1.8)*scale)))
                ya,yb=round((top+gap*.8)*scale),round((top+gap*4.2)*scale)
                cut_dots=ink[ya:yb,max(0,xa):min(ink.shape[1],xb)]
                if not cut_dots.size: continue
                dots=[]
                for x,y,w,h,area in cv2.connectedComponentsWithStats(cut_dots,8)[2][1:]:
                    if gap*scale*.12<=w<=gap*scale*.5 and gap*scale*.12<=h<=gap*scale*.5 and .65<w/h<1.5 and area>w*h*.5:
                        dots.append((x+w/2,y+h/2))
                if any(abs(x-xx)<gap*scale*.2 and gap*scale*1.6<abs(y-yy)<gap*scale*2.4 for x,y in dots for xx,yy in dots):
                    bar[field]=True if field=='repeatStart' else 2
        header=[s for s in spans if left-gap<=s['bbox'][0]<right+gap and top-gap*9 < (s['bbox'][1]+s['bbox'][3])/2 < top+gap*.2]
        # Only image headers need native text OCR; vector text keeps exact glyphs.
        # Brackets with tiny digits need a larger crop. Other headers use
        # vector text or the shared page OCR; do not launch OCR per staff.
        ya,yb=max(0,round((top-gap*7)*scale)),round((top-gap*.1)*scale)
        xa,xb=round(left*scale),round(right*scale)
        cut=ink[ya:yb,xa:xb]
        horizontal=cv2.morphologyEx(cut,cv2.MORPH_OPEN,np.ones((1,max(12,round(gap*scale*5))),np.uint8))
        bracket = False
        for x,y,w,h,_ in cv2.connectedComponentsWithStats(horizontal,8)[2][1:]:
            if h > gap*scale*.35: continue
            vertical=cut[y:min(cut.shape[0],y+round(gap*scale*1.5)),max(0,x-2):x+3]
            if vertical.size and (vertical.sum(axis=0)>gap*scale*.7).any(): bracket=True
        if bracket and not any(re.fullmatch(r'[1-8]\s*[.、]?',s['text'].strip()) for s in header):
            from text_ocr import read_words
            header += read_words(page,fitz.Rect(max(0,left),max(0,top-gap*8),min(page.rect.width,right),top+gap*.1),scale=5)
        lines=[]
        for span in sorted(header,key=lambda s:s['bbox'][1]):
            y=(span['bbox'][1]+span['bbox'][3])/2
            line=next((v for v in lines if abs(v[0]-y)<gap*.7),None)
            if line is None: lines.append([y,[span]])
            else: line[1].append(span)
        for y,items in lines:
            ordered=sorted(items,key=lambda s:s['bbox'][0]); text=' '.join(s['text'] for s in ordered)
            match=re.search(r'D\s*\.?\s*([SC])\s*\.?\s*(?:al\s*)?(Fine|Coda)?',text,re.I)
            if match:
                # Navigation instructions occur at the end of their bar.
                anchor=next((s for s in ordered if re.search(r'D\s*\.?[SC]|D\.',s['text'],re.I)),ordered[-1])
                x=(anchor['bbox'][0]+anchor['bbox'][2])/2
                bar=next((m for m in bars if m['bbox'][0]<=x<m['bbox'][2]),bars[-1])
                bar['navigation']={'kind':'ds' if match[1].upper()=='S' else 'dc','ending':match[2].lower() if match[2] else 'end'}
            else:
                for span in ordered:
                    text=span['text'].strip(); x=(span['bbox'][0]+span['bbox'][2])/2
                    bar=next((m for m in bars if m['bbox'][0]-gap*.2<=x<m['bbox'][2]),bars[-1])
                    if re.fullmatch('Fine',text,re.I): bar['fine']=True
                    if re.search(r'(To|al|Da)\s*Coda',text,re.I): bar['toCoda']=True
                    if '\ue047' in text: bar['segno']=True
                    if '\ue048' in text: bar['coda']=True
        # Match outlined Segno/Coda as silhouettes; no font encoding required.
        _,labels,stats,_=cv2.connectedComponentsWithStats(cut,8)
        for label,(x,y,w,h,area) in enumerate(stats[1:],1):
            if not gap*scale*.65<w<gap*scale*4 or not gap*scale*1.2<h<gap*scale*4.5: continue
            code,score,_=classify((labels[y:y+h,x:x+w]==label).astype(np.uint8),(0xE047,0xE048))
            if score<.80: continue
            cx=(xa+x+w/2)/scale
            bar=next((m for m in bars if m['bbox'][0]-gap*.3<=cx<m['bbox'][2]),bars[-1])
            bar['segno' if code==0xE047 else 'coda']=True
        # Text labels also cover short/open brackets, including a bracket
        # broken at a staff boundary. Scope ends at the next label or Segno.
        ending_labels=[s for s in header if re.fullmatch(r'\s*[1-8](?:\s*[,，]\s*[1-8])*\s*[.、]\s*',s['text'])]
        for label in ending_labels:
            x=label['bbox'][0]
            first=next((m for m in bars if m['bbox'][0]-gap*.5<=x<m['bbox'][2]),None)
            if not first: continue
            subsequent=[m['bbox'][0] for m in bars if m['bbox'][0]>first['bbox'][0] and (m.get('segno') or m.get('coda'))]
            subsequent += [s['bbox'][0] for s in ending_labels if s['bbox'][0]>x+gap]
            endpoint=min(subsequent,default=right)
            # Prefer an explicit vector bracket endpoint when available.
            ly=label['bbox'][1]
            candidates=[]
            for drawing in page.get_drawings():
                for item in drawing['items']:
                    if item[0]!='l': continue
                    a,b=item[1:3]
                    if abs(a.y-b.y)<gap*.15 and min(a.x,b.x)-gap<=x<min(a.x,b.x)+gap*5 and abs(a.y-ly)<gap*2.5 and abs(a.x-b.x)>gap*5:
                        candidates.append(max(a.x,b.x))
            if candidates: endpoint=min(endpoint,max(candidates))
            for m in bars:
                if first['bbox'][0]<=m['bbox'][0] and m['bbox'][0]+gap<endpoint: m['endings']=[int(n) for n in re.findall('[1-8]',label['text'])]
        # A labelled horizontal bracket defines all ending bars it covers.
        horizontal=cv2.morphologyEx(cut,cv2.MORPH_OPEN,np.ones((1,max(12,round(gap*scale*5))),np.uint8))
        _,_,segments,_=cv2.connectedComponentsWithStats(horizontal,8)
        for x,y,w,h,_ in segments[1:]:
            if h>gap*scale*.35: continue
            x0,x1,yy=(xa+x)/scale,(xa+x+w)/scale,(ya+y)/scale
            labels_here=[s for s in header if x0-gap*.5<s['bbox'][0]<x0+gap*5 and abs(s['bbox'][1]-yy)<gap*2.5 and re.fullmatch(r'[1-8](?:\s*[,，]\s*[1-8])*\s*[.、]?',s['text'].strip())]
            if not labels_here: continue
            label=min(labels_here,key=lambda s:abs(s['bbox'][0]-x0))
            endings=[int(n) for n in re.findall('[1-8]',label['text'])]
            for m in bars:
                if m['bbox'][0]+gap<x1 and m['bbox'][2]-gap>x0: m['endings']=endings
