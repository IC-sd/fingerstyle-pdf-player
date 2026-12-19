import { midi, model, Settings } from '@coderline/alphatab';
import { applySectionCapos } from './music';

/** Physical strings 1 (high E) to 6 (low E); channel 9 remains percussion. */
export const GUITAR_CHANNELS = [[0, 1], [2, 3], [4, 5], [6, 7], [8, 10], [11, 12]] as const;

function brushOffset(beat: model.Beat, note: model.Note): number {
  if (beat.brushType === model.BrushType.None || note.isTieDestination) return 0;
  const strings = beat.notes.filter(n => !n.isTieDestination).map(n => n.string);
  const down = beat.brushType === model.BrushType.BrushDown || beat.brushType === model.BrushType.ArpeggioDown;
  strings.sort((a, b) => down ? a - b : b - a);
  return strings.length > 1 ? strings.indexOf(note.string) * Math.trunc(beat.brushDuration / (strings.length - 1)) : 0;
}

interface SourceNote { note: model.Note; tick: number; voice: number; maximum: number }
const noteKey = (track: number, tick: number, key: number) => `${track}:${tick}:${key}`;
function firstAfter(ticks: number[], tick: number): number | undefined {
  let lo = 0, hi = ticks.length;
  while (lo < hi) { const mid = (lo + hi) >>> 1; if (ticks[mid] <= tick) lo = mid + 1; else hi = mid; }
  return ticks[lo];
}

/**
 * Keep the rendered TAB untouched and compile an audio copy with one sampled
 * instrument per physical string. alphaTab still owns grace, technique, tempo,
 * repeat and MIDI timing; this adapter adds natural acoustic string decay.
 */
export function buildGuitarMidi(score: model.Score, settings = new Settings(), fingerstyle = false): midi.MidiFile {
  if (!score.tracks[0]) throw new Error('乐谱没有吉他音轨');
  const serialized = JSON.parse(model.JsonConverter.scoreToJson(score));
  const originalTrack = serialized.tracks[0];
  const extraTracks = serialized.tracks.slice(1);
  serialized.tracks = GUITAR_CHANNELS.map(([primary, secondary], stringIndex) => {
    const track = JSON.parse(JSON.stringify(originalTrack));
    track.playbackinfo.program = 25 + stringIndex;
    track.playbackinfo.primarychannel = primary;
    track.playbackinfo.secondarychannel = secondary;
    track.playbackinfo.bank = 0;
    for (const staff of track.staves) for (const bar of staff.bars) for (const voice of bar.voices) for (const beat of voice.beats) {
      beat.notes = beat.notes.filter((n: { string: number }) => n.string === 6 - stringIndex);
      // finish() adds an initial instrument automation. Do not copy program 25
      // into every string's independently mapped sample preset.
      beat.automations = beat.automations.filter((a: { type: number }) => a.type !== model.AutomationType.Instrument && a.type !== model.AutomationType.Bank);
      // Retain empty grace beats: removing them changes stolen time, including
      // other strings' first attack and the native player's tick shift.
    }
    return track;
  }).concat(extraTracks);
  const audio = model.JsonConverter.jsObjectToScore(serialized, settings);
  const sourceStaff = score.tracks[0].staves[0];
  const capos = sourceStaff.bars.map(bar => bar.staff.capo);
  audio.tracks.slice(0, 6).forEach(track => {
    // JSON cloning restores a single staff-wide capo. Reattach the section
    // values before synthesis, including on natural harmonics and slides.
    applySectionCapos(track.staves[0], capos);
    track.staves.forEach((staff, staffIndex) => staff.bars.forEach((bar, barIndex) => bar.voices.forEach((voice, voiceIndex) => voice.beats.forEach((beat, beatIndex) => {
      const source = score.tracks[0].staves[staffIndex].bars[barIndex].voices[voiceIndex].beats[beatIndex];
      const note = beat.notes[0];
      if (note) {
        const original = source.notes.find(n => n.string === note.string)!;
        const offset = brushOffset(source, original);
        // With one string per track alphaTab would see a one-note brush. Move
        // its audio beat instead so its own slide/bend/tie code sees the right
        // attack and remaining duration as well as the right NoteOn event.
        beat.playbackStart += offset;
        beat.playbackDuration = Math.max(1, beat.playbackDuration - offset);
      }
      beat.brushType = model.BrushType.None;
      // A split track's other strings become rests. Native let-ring would
      // stop there, so apply resonance from the original voice below instead.
      beat.notes.forEach(n => { n.isLetRing = false; });
    }))));
  });

  const file = new midi.MidiFile();
  const generator = new midi.MidiFileGenerator(audio, settings, new midi.AlphaSynthMidiFileHandler(file));
  generator.applyTranspositionPitches = false;
  generator.generate();
  const sources = new Map<string, SourceNote>();
  const rests = new Map<number, number[]>();
  const occurrences = generator.tickLookup.masterBars;
  const songEnd = (occurrences.at(-1)?.end ?? 0) + file.tickShift;
  for (const occurrence of occurrences) {
    const bar = sourceStaff.bars[occurrence.masterBar.index];
    const nextBar = sourceStaff.bars[bar.index + 1];
    const capoChange = nextBar && nextBar.staff.capo !== bar.staff.capo;
    for (const voice of bar.voices) for (const beat of voice.beats) {
      const start = occurrence.start + beat.playbackStart + file.tickShift;
      if (beat.isRest && beat.graceType === model.GraceType.None) {
        const times = rests.get(voice.index) ?? []; times.push(start); rests.set(voice.index, times);
      }
      for (const note of beat.notes) {
        const physical = 6 - note.string;
        const tick = start + brushOffset(beat, note);
        sources.set(noteKey(physical, tick, note.calculateRealValue(false, true)), {
          note, tick, voice: voice.index, maximum: Math.min(songEnd, capoChange ? occurrence.end + file.tickShift : start + occurrence.end - occurrence.start),
        });
      }
    }
  }

  const events = file.events.slice();
  if (fingerstyle) applyFingerstyleDynamics(events, sources);
  const attacks = events.filter((e): e is midi.NoteOnEvent => e instanceof midi.NoteOnEvent && e.track < 6);
  const following = new Map<midi.NoteOnEvent, midi.NoteOnEvent>();
  const last = new Map<number, midi.NoteOnEvent>();
  for (const attack of attacks) {
    const previous = last.get(attack.track);
    if (previous) following.set(previous, attack);
    last.set(attack.track, attack);
  }
  const pending = new Map<string, midi.NoteOnEvent[]>();
  for (const event of events) {
    if (!(event instanceof midi.NoteOnEvent || event instanceof midi.NoteOffEvent) || event.track >= 6) continue;
    const key = `${event.track}:${event.channel}:${event.noteKey}`;
    const queue = pending.get(key) ?? [];
    if (event instanceof midi.NoteOnEvent) { queue.push(event); pending.set(key, queue); continue; }
    const attack = queue.shift();
    if (!attack) continue;
    const source = sources.get(noteKey(attack.track, attack.tick, attack.noteKey));
    if (!source) continue;
    const n = source.note;
    // A bend and return is printed over the first note. alphaTab spreads
    // the curve over the entire tie chain. Keep the sustain at resting pitch.
    if (n.isTieOrigin && n.hasBend && n.bendPoints?.at(-1)?.value === 0) {
      const span = event.tick - attack.tick;
      const written = n.beat.playbackDuration - brushOffset(n.beat, n);
      if (span > written && written > 0) {
        for (const bend of events) {
          if (!(bend instanceof midi.NoteBendEvent) || bend.track !== attack.track
              || bend.channel !== attack.channel || bend.noteKey !== attack.noteKey
              || bend.tick <= attack.tick || bend.tick > event.tick) continue;
          bend.tick = attack.tick + Math.round((bend.tick - attack.tick) * written / span);
        }
      }
    }
    // Written ties, grace timing, short dead notes and deliberate damping keep
    // alphaTab's original gates. Sustain never invents an additional attack.
    if (n.isTieOrigin || n.isTieDestination || n.isDead || n.isPalmMute || n.isStaccato || n.beat.graceType !== model.GraceType.None) continue;
    const next = following.get(attack);
    const rest = firstAfter(rests.get(source.voice) ?? [], attack.tick);
    const end = Math.min(source.maximum, next?.tick ?? songEnd, rest ?? songEnd);
    event.tick = Math.max(attack.tick + 1, Math.min(songEnd, end));
  }
  // Reinsert after gate changes to preserve the sorted MIDI invariant. Release
  // the preceding same-pitch note before the next pluck at an equal tick.
  events.sort((a, b) => a.tick - b.tick || Number(b instanceof midi.NoteOffEvent) - Number(a instanceof midi.NoteOffEvent));
  file.tracks.length = 0;
  for (const event of events) file.addEvent(event);
  return file;
}

/**
 * Shape the pluck, leaving alphaTab's timing, note gates and bends untouched.
 * Work per physical string, before the synth picks a velocity sample layer.
 * No random jitter, so a loop sounds the same every time it repeats.
 */
function applyFingerstyleDynamics(events: midi.MidiEvent[], sources: Map<string, SourceNote>) {
  for (const event of events) {
    if (!(event instanceof midi.NoteOnEvent) || !event.noteVelocity) continue;
    if (event.channel === 9) {
      // A full-strength snare masks simultaneous treble plucks.
      event.noteVelocity = Math.max(1, Math.round(event.noteVelocity * (event.noteKey === 38 ? .68 : .77)));
      continue;
    }
    const source = sources.get(noteKey(event.track, event.tick, event.noteKey));
    if (!source) continue;
    const n = source.note, b = n.beat;
    const chord = b.notes.filter(t => !t.isTieDestination && !t.isDead);
    const highest = Math.max(...chord.map(t => t.string));
    const melody = n.string === highest && n.string >= 4;
    const bass = n.string <= 2;
    // Use the printed position, not the spread time of a brush.
    const pulse = 3840 / b.voice.bar.masterBar.timeSignatureDenominator;
    const accent = b.playbackStart === 0 ? 4 : b.playbackStart % pulse === 0 ? 1 : -3;
    let delta = accent;
    if (n.isDead) delta -= 23;
    else if (b.graceType !== model.GraceType.None) delta -= 16;
    else {
      if (chord.length > 1) {
        delta += melody ? 3 : bass ? -6 : -11;
        if (chord.length >= 4) delta -= 3;
      } else if (bass) delta -= 4;
      if (n.isPalmMute) delta -= 7;
      if (n.harmonicType !== model.HarmonicType.None) delta += 3;
      if (n.hammerPullOrigin || b.tap) delta = Math.min(delta, -4);
      if (b.brushType === model.BrushType.BrushUp) delta -= 5;
    }
    event.noteVelocity = Math.max(1, Math.min(127, event.noteVelocity + delta));
  }
}

/** Called from api.midiLoad before alphaTab loads its native synthesizer. */
export function replaceGuitarMidi(target: midi.MidiFile, score: model.Score, settings?: Settings, fingerstyle = false): void {
  const guitar = buildGuitarMidi(score, settings, fingerstyle);
  if (guitar.tickShift !== target.tickShift) throw new Error('吉他音频与乐谱的装饰音时间未对齐');
  target.format = guitar.format;
  target.division = guitar.division;
  target.tickShift = guitar.tickShift;
  target.tracks.splice(0, target.tracks.length, ...guitar.tracks);
}
