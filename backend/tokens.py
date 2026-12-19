"""Convert model tokens to editable score candidates, never trusted playback."""
import re


def decode_tokens(tokens, meter=(4, 4)):
    bars, bar, beat, note = [], None, None, None
    issues = []
    pending = {}
    def finish_beat():
        if beat is None:
            return
        dots = beat.get('dots', 0)
        ratio = beat.get('tuplet', [1, 1])
        beat['duration'] = 4 / beat['denominator'] * (2 - 1 / 2 ** dots) * ratio[1] / ratio[0]
        beat['dotted'] = dots > 0
        beat['offset'] = sum(b['duration'] for b in bar['beats'])
        bar['beats'].append(beat.copy())
    def finish_bar():
        if bar is None:
            return
        finish_beat()
        bar['issues'] = list(dict.fromkeys(issues))
        total = sum(b['duration'] for b in bar['beats'])
        expected = bar['meter'][0] * 4 / bar['meter'][1]
        if abs(total - expected) > .001 and not (bar.get('pickup') and 0 < total < expected):
            bar['issues'].append(f'时值合计 {total:g} 拍，应为 {expected:g} 拍')
        bars.append(bar)
    for token in tokens:
        match = re.fullmatch(r'TS_(\d+)_(\d+)', token)
        if match:
            meter = tuple(map(int, match.groups()))
            if bar and not bar['beats'] and beat is None:
                bar['meter'] = list(meter)
        elif token == 'BAR':
            finish_bar()
            bar = {'meter': list(meter), 'beats': [], **pending}
            pending, issues, beat, note = {}, [], None, None
        elif token == 'END_BAR':
            finish_bar()
            bar, beat, note, issues = None, None, None, []
        elif token == 'BEAT' and bar is not None:
            finish_beat()
            beat = {'denominator': 4, 'dots': 0, 'notes': [], 'hammerToNext': False}
            note = None
        elif token.startswith('DUR_') and beat is not None:
            beat['denominator'] = int(token[4:])
        elif token.startswith('DOTS_') and beat is not None:
            beat['dots'] = int(token[5:])
        elif token.startswith('TUPLET_') and beat is not None:
            beat['tuplet'] = list(map(int, token[7:].split('_')))
        elif (match := re.fullmatch(r'N_S([1-6])_F(\d+|X)', token)) and beat is not None:
            note = {'string': 7 - int(match[1]), 'fret': 0 if match[2] == 'X' else int(match[2])}
            if match[2] == 'X': note['dead'] = True
            beat['notes'].append(note)
        elif token == 'REST':
            if beat is not None: beat['notes'] = []
        elif token in ('REPEAT_START', 'ANACRUSIS'):
            (bar if bar is not None else pending)['repeatStart' if token == 'REPEAT_START' else 'pickup'] = True
        elif token.startswith('REPEAT_END_'):
            if bar is not None: bar['repeatEnd'] = int(token[11:])
            elif bars: bars[-1]['repeatEnd'] = int(token[11:])
        elif token.startswith('ALT_ENDING_'):
            mask = int(token[11:])
            (bar if bar is not None else pending)['endings'] = [i + 1 for i in range(8) if mask & (1 << i)]
        elif re.fullmatch(r'TEMPO_\d+', token):
            (bar if bar is not None else pending)['tempo'] = int(token[6:])
        elif token.startswith('BTECH_') and beat is not None:
            beat['stroke'] = 'down' if token.endswith('DOWN') else 'up'
        elif token == 'NTECH_LEGATO_ORIGIN' and beat is not None:
            beat['hammerToNext'] = True
        elif token == 'NTECH_TIE_DEST' and note is not None:
            note['tie'] = True
        elif token.startswith('NTECH_SLIDE_OUT_') and note is not None:
            note['slide'] = True
        elif token.startswith('NTECH_HARMONIC_') and note is not None:
            value = token[15:]
            if value in ('NATURAL', 'ARTIFICIAL', 'TAP'):
                note['harmonic'] = {'type': value.lower(), 'touch': note['fret'] if value == 'NATURAL' else 12}
            elif value.startswith('VALUE_'):
                note.setdefault('harmonic', {'type': 'natural', 'touch': 12})['touch'] = float(value[6:].replace('P', '.'))
            else: issues.append(f'需核对技巧 {token}')
        elif token.startswith(('DYN_', 'CAPO_', 'TUNING_', 'TEMPO_TEXT_')) or token in ('DOUBLE_BAR', 'NTECH_TIE_START'):
            continue
        else:
            issues.append(f'需核对符号 {token}')
    finish_bar()
    return bars
