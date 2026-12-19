"""Recognize a selected system again without replacing confirmed corrections."""
import argparse
import io
import json
import sys

import fitz
from raster import detect_layout
from recognizer import detect_staffs, parse_page
from tokens import decode_tokens
from tuning import evidence


def vector_selection(page, measures, cache):
    """Use the original vector strokes only when the bar bounds still match."""
    if not all(m.get('source') == 'vector' for m in measures):
        return None
    if 'vector-bars' not in cache:
        _, cache['vector-bars'] = parse_page(page, page.number, 0, measures[0]['meter'])
    result = []
    for old in measures:
        matches = [bar for bar in cache['vector-bars'] if bar.get('source') == 'vector'
                   and bar['meter'] == old['meter']
                   and all(abs(a-b) < .1 for a,b in zip(old['bbox'], bar['bbox']))]
        if len(matches) != 1:
            return None
        bar = matches[0]
        # The editor owns the ID, navigation, repeats, tempo, capo and layout.
        fresh = {**old, **{key: bar[key] for key in ('beats', 'issues', 'status', 'unresolved', 'staffGeometry', 'evidence')},
                 'voices': [], 'confirmed': False}
        for key in ('rhythmRecovery', 'scaleCheck'):
            if key in bar:
                fresh[key] = bar[key]
            else:
                fresh.pop(key, None)
        result.append(fresh)
    return result


def recognize_selection(pdf, document, ids, mode, model_dir=None):
    selected = set(ids)
    groups = {}
    for m in document['measures']:
        if m['id'] in selected and not m['confirmed']:
            groups.setdefault((m['page'], m['staff']), []).append(m)
    if not groups: raise ValueError('选区内没有未确认的小节；已确认校正会保留')
    model = None
    if mode == 'neural':
        from neural import TabModel
        model = TabModel(model_dir)
    completed = 0
    render_caches = {}
    with fitz.open(pdf) as source:
        for (page_index, staff_index), chosen in groups.items():
            page = source[page_index]
            all_measures = [m for m in document['measures'] if m['page'] == page_index and m['staff'] == staff_index]
            render_caches = {page_index: render_caches.get(page_index, {})}
            cache = render_caches[page_index]
            results = vector_selection(page, chosen, cache) if mode == 'optical' else None
            if results is None:
                if 'layout' not in cache:
                    staffs = detect_layout(page)
                    if not staffs:
                        staffs = detect_staffs(page.get_drawings(), page.rect.width)
                        for staff in staffs: staff['boundaries'] = [staff['left'], staff['right']]
                    cache['layout'] = staffs
                center = (chosen[0]['bbox'][1] + chosen[0]['bbox'][3]) / 2
                staff = min(cache['layout'], key=lambda s: abs((s['ys'][0] + s['ys'][-1]) / 2 - center), default=None)
                if not staff: raise ValueError('此页面无法定位六条弦线，请用手动音符校正')
            if mode == 'optical' and results is None:
                from optical import recognize_system
                # Release the previous page's raster data before processing a
                # new page. Three render sizes are shared by all its staves.
                results = recognize_system(page, staff, all_measures, cache)
                from printed_rhythm import recover_page
                recover_page(page, results, cache)
                if all_measures[-1]['id'] == document['measures'][-1]['id']:
                    from tab_marks import short_ending
                    short_ending(page, results, cache)
            elif mode == 'neural':
                from PIL import Image
                gap = staff['gap']
                clip = fitz.Rect(min(m['bbox'][0] for m in all_measures) - 2, max(0, staff['ys'][0] - gap * 3), max(m['bbox'][2] for m in all_measures) + 2, min(page.rect.height, staff['ys'][-1] + gap * 4))
                pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), clip=clip, colorspace=fitz.csGRAY, alpha=False)
                result = model.read(Image.open(io.BytesIO(pix.tobytes('png'))))
                bars = decode_tokens(result['tokens'], chosen[0]['meter'])
                results = []
                if not result['complete'] or len(bars) != len(all_measures):
                    for m in chosen: m['issues'] = list(dict.fromkeys([*m['issues'], f'模型结果未对齐：{len(bars)} 小节，原谱定位 {len(all_measures)} 小节，未覆盖已有音符']))
                else:
                    for original, bar in zip(all_measures, bars):
                        total = sum(b['duration'] for b in bar['beats']) or 1
                        for beat in bar['beats']:
                            beat['rhythmEvidence'] = evidence('inferred', '模型生成的时值草稿，请逐拍确认')
                            beat['x'] = original['bbox'][0] + (original['bbox'][2] - original['bbox'][0]) * (beat['offset'] + beat['duration'] / 2) / total
                            for note in beat['notes']: note['bbox'] = original['bbox'][:]
                        results.append({**original, **bar, 'voices': [], 'source': 'neural', 'status': 'review', 'confirmed': False, 'unresolved': [],
                                        'evidence': {key: evidence('inferred', '模型生成的草稿，请对照原谱确认') for key in ('pitch', 'rhythm')},
                                        'issues': ['模型识谱草稿，请逐音核对；置信度不代表正确率', *bar['issues']]})
            mapping = {r['id']: r for r in results}
            for original in chosen:
                if original['id'] in mapping:
                    replacement = mapping[original['id']]
                    if mode == 'neural':
                        # These candidates describe the previous optical draft,
                        # not the newly aligned model result.
                        replacement.pop('scaleCheck', None)
                        original.pop('scaleCheck', None)
                        replacement.pop('rhythmRecovery', None)
                        original.pop('rhythmRecovery', None)
                    for key in ('rhythmRecovery', 'scaleCheck'):
                        if key not in replacement:
                            original.pop(key, None)
                    original.update(replacement)
            completed += 1
            print(json.dumps({'progress': True, 'completed': completed, 'total': len(groups), 'message': f'已识别第 {page_index + 1} 页，第 {staff_index + 1} 行'}, ensure_ascii=False), flush=True)
        from links import resolve_document_links
        resolve_document_links(document, source, selected)
    return document


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('pdf')
    parser.add_argument('--mode', choices=['optical', 'neural'], default='optical')
    parser.add_argument('--model-dir')
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        request = json.load(sys.stdin)
        result = recognize_selection(args.pdf, request['document'], request['ids'], args.mode, args.model_dir)
        print(json.dumps({'ok': True, 'document': result}, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__': main()
