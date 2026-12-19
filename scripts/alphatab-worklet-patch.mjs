// alphaTab 1.8.4, Copyright 2026 Daniel Kuschny and Contributors, MPL-2.0.
// Reproducible local lifecycle fix; original source is shipped in
// backend/licenses/alphaTab-worklet-source.txt. No node_modules mutation.
import crypto from 'node:crypto';

export function patchWorkletLifecycle(input) {
  const code = input.replaceAll('\r\n', '\n');
  const start = code.indexOf('class AlphaSynthAudioWorkletOutput extends ');
  if (start < 0) throw new Error('alphaTab worklet class missing');
  const end = code.indexOf('\n}', start) + 2;
  const original = code.slice(start, end);
  const sha = crypto.createHash('sha256').update(original).digest('hex');
  if (sha !== '963fe3b8cea40d0671c26a4368437f25f7cfe6ba3d1a6e29a8cd46607136208d') throw new Error('alphaTab worklet changed; review the lifecycle fix before upgrading');
  let patched = original.replace('\t\tsuper.play();\n\t\tconst ctx = this.context;',
    '\t\tsuper.play();\n\t\tconst source = this.source;\n\t\t// Start the silent input immediately so pause is valid while addModule is pending.\n\t\tsource.start(0);\n\t\tconst ctx = this.context;');
  patched = patched.replace('BrowserUiFacade.createAlphaSynthAudioWorklet(ctx, this._settings).then(() => {',
    'BrowserUiFacade.createAlphaSynthAudioWorklet(ctx, this._settings).then(() => {\n\t\t\t// A pause, seek, reload or destroy invalidates this pending start.\n\t\t\tif (this.source !== source || this.context !== ctx) return;');
  patched = patched.replace('this.source.connect(this._worklet);\n\t\t\tthis.source.start(0);', 'source.connect(this._worklet);');
  if (patched === original || !patched.includes('if (this.source !== source || this.context !== ctx) return;')) throw new Error('Worklet lifecycle fix did not apply');
  return code.slice(0,start) + patched + code.slice(end);
}

function patchClassMethod(code, className, method, expectedSha, transform) {
  const start = code.indexOf(`class ${className} `);
  if (start < 0) throw new Error(`alphaTab ${className} class missing`);
  const methodStart = code.indexOf(`\n\t${method}(`, start) + 1;
  const methodEnd = code.indexOf('\n\t}', methodStart) + 3;
  if (methodStart <= start || methodEnd <= methodStart) throw new Error(`alphaTab ${className}.${method} missing`);
  const original = code.slice(methodStart, methodEnd);
  const sha = crypto.createHash('sha256').update(original).digest('hex');
  if (sha !== expectedSha) throw new Error(`alphaTab ${className}.${method} changed; review the pause fix before upgrading (${sha})`);
  const patched = transform(original);
  if (patched === original) throw new Error(`alphaTab ${className}.${method} pause fix did not apply`);
  return code.slice(0, methodStart) + patched + code.slice(methodEnd);
}

// Worklets discard queued PCM on pause and speed changes. Rewind the sequencer
// to its audio clock inside the synth worker. Reconstructing elapsed samples
// uses the rates already played, never the new rate for the entire past.
// The exact upstream methods are distributed in alphaTab-pause-source.txt.
export function patchPausePosition(input) {
  let code = input.replaceAll('\r\n', '\n');
  code = patchClassMethod(code, 'AlphaSynthBase', 'updatePlaybackSpeed', '026bde94867da04f2855b626e24f1f5b432f38d21f04e78248b5e2263e9364c8', () => `\tupdatePlaybackSpeed(value) {
\t\tconst sequencer = this.sequencer;
\t\tconst oldSpeed = sequencer.playbackSpeed;
\t\tif (value === oldSpeed) return;
\t\tif (sequencer.isPlayingMain || sequencer.isPlayingCountIn) {
\t\t\tconst position = this.timePosition;
\t\t\tconst scoreTime = sequencer.isPlayingMain ? position * oldSpeed : sequencer._mainState.currentTime;
\t\t\tif (sequencer._continuousVoiceState !== sequencer._mainState) {
\t\t\t\tsequencer._continuousVoiceState = sequencer._mainState;
\t\t\t\tsequencer._continuousVoiceSpeeds = [{ time: 0, speed: oldSpeed }];
\t\t\t}
\t\t\tif (sequencer.isPlayingMain) {
\t\t\t\tconst restoring = sequencer._restorePausedVoices;
\t\t\t\tsequencer._restorePausedVoices = true;
\t\t\t\ttry { this.timePosition = position; }
\t\t\t\tfinally { sequencer._restorePausedVoices = restoring; }
\t\t\t}
\t\t\t// Record only rates actually selected in this pass. A discontinuous
\t\t\t// seek/loop clears the timeline in mainSeek below.
\t\t\tsequencer._continuousVoiceSpeeds = sequencer._continuousVoiceSpeeds.filter(part => part.time < scoreTime);
\t\t\tsequencer._continuousVoiceSpeeds.push({ time: scoreTime, speed: value });
\t\t\tsequencer.playbackSpeed = value;
\t\t\tthis.updateTimePosition(position * oldSpeed / value, true);
\t\t} else {
\t\t\t// Keep native one-time MIDI position handling.
\t\t\tsequencer.playbackSpeed = value;
\t\t\tthis.timePosition = this.timePosition * (oldSpeed / value);
\t\t}
\t}`);
  code = patchClassMethod(code, 'AlphaSynthBase', 'pause', 'f6e0e818a3ee0d2510d1dc2101c645fdc791800c11d2a46b8aa2f9ef25d9453b', original => original
    .replace('\n\t\tthis.stateChanged.trigger(new PlayerStateChangedEventArgs(this.state, false));', '')
    .replace('\n\t\tthis.synthesizer.noteOffAll(false);', '\n\t\tthis.synthesizer.noteOffAll(false);\n\t\tif (this.sequencer.isPlayingMain) {\n\t\t\tthis.sequencer._restorePausedVoices = true;\n\t\t\ttry { this.timePosition = this._timePosition; }\n\t\t\tfinally { this.sequencer._restorePausedVoices = false; }\n\t\t}\n\t\tthis.stateChanged.trigger(new PlayerStateChangedEventArgs(this.state, false));'));
  code = patchClassMethod(code, 'AlphaSynthBase', 'checkForFinish', '1b4fca1309af75f924054cfb4df26c815f2d852f46a72b1a7e4e7da13f778d56', original => original.replace(
    '\t\t\t\t\tthis.sequencer.resetCountIn();\n\t\t\t\t\tthis.timePosition = this.sequencer.currentTime;', `\t\t\t\t\tthis.sequencer.resetCountIn();
\t\t\t\t\tconst mainPosition = this.sequencer.currentTime;
\t\t\t\t\tconst restoring = this.sequencer._restorePausedVoices;
\t\t\t\t\tthis.sequencer._restorePausedVoices = true;
\t\t\t\t\ttry {
\t\t\t\t\t\t// Count-in stops the guitar voices. Rebuild the paused main
\t\t\t\t\t\t// position once, without publishing a temporary seek to zero.
\t\t\t\t\t\tthis.synthesizer.noteOffAll(true);
\t\t\t\t\t\tthis.sequencer.mainSeek(0);
\t\t\t\t\t\tthis.timePosition = mainPosition;
\t\t\t\t\t} finally { this.sequencer._restorePausedVoices = restoring; }`));
  code = patchClassMethod(code, 'MidiFileSequencer', 'mainSeek', '8a2e5ff7ce4797104207dac750932d6921ffb163c949fc7e90e8a64d6ad4e08d', original => original.replace('\n\t\ttimePosition *= this.playbackSpeed;', `
\t\tif (!this._restorePausedVoices) {
\t\t\tthis._continuousVoiceState = this._mainState;
\t\t\tthis._continuousVoiceSpeeds = [{ time: 0, speed: this.playbackSpeed }];
\t\t}
\t\ttimePosition *= this.playbackSpeed;`));
  code = patchClassMethod(code, 'MidiFileSequencer', '_mainSilentProcess', '424775f3345bb2bc7e1e4a31a732eba39547d3b651d1954eecacf33aca276c5e', original => original
    .replace('\n\t\t\twhile (this._mainState.currentTime < finalTime)', `
\t\t\tif (this._restorePausedVoices) {
\t\t\t\t// Native silent synthesis kills voices. Discard real PCM instead,
\t\t\t\t// preserving sample/envelope age across each elapsed speed segment.
\t\t\t\tconst scratch = new Float32Array(SynthConstants.MicroBufferSize * SynthConstants.AudioChannels);
\t\t\t\tconst speed = this.playbackSpeed;
\t\t\t\tconst history = this._continuousVoiceState === this._mainState && this._continuousVoiceSpeeds?.length
\t\t\t\t\t? this._continuousVoiceSpeeds : [{ time: 0, speed }];
\t\t\t\tlet part = 0;
\t\t\t\ttry {
\t\t\t\t\twhile (this._mainState.currentTime < finalTime) {
\t\t\t\t\t\twhile (part + 1 < history.length && history[part + 1].time <= this._mainState.currentTime) part++;
\t\t\t\t\t\tthis.playbackSpeed = history[part].speed;
\t\t\t\t\t\tconst end = Math.min(finalTime, part + 1 < history.length ? history[part + 1].time : finalTime);
\t\t\t\t\t\tconst remaining = end - this._mainState.currentTime;
\t\t\t\t\t\tconst frames = Math.min(SynthConstants.MicroBufferSize, Math.ceil(remaining / this.playbackSpeed * this._synthesizer.outSampleRate / 1000));
\t\t\t\t\t\tthis._fillMidiEventQueueLimited(remaining);
\t\t\t\t\t\tscratch.fill(0);
\t\t\t\t\t\tthis._synthesizer.synthesize(scratch, 0, frames);
\t\t\t\t\t}
\t\t\t\t} finally { this.playbackSpeed = speed; }
\t\t\t} else while (this._mainState.currentTime < finalTime)`));
  code = patchClassMethod(code, 'AlphaSynthBase', '_onSamplesPlayed', 'c7d97975cbdd6cdfa2878b64a38b3238ba28b4923f7ff0b59b62b23bbbb2c8a6', original => original
    .replace('if (sampleCount === 0) return;', 'if (this.state !== PlayerState.Playing || sampleCount === 0) return;'));
  code = patchClassMethod(code, 'AlphaTabApiBase', '_onPlayerStateChanged', 'd5ea140d32deee0656fc12bdaf76a9238c65b36480e97fac3e04ef80a0328eef', original => original
    .replace(/\n\t\t\tconst currentBeat = this\._currentBeat;[\s\S]*?\n\t\t\t}/, '\n\t\t\t// The synth worker preserves the exact played position when pausing.\n\t\t\tthis.scrollToCursor();'));
  return code;
}

export function alphaTabWorkletLifecycle() {
  return { name: 'alphatab-worklet-lifecycle', enforce: 'pre',
    transform(code, id) {
      if (!id.replaceAll('\\','/').endsWith('/@coderline/alphatab/dist/alphaTab.core.mjs')) return null;
      return { code: patchPausePosition(patchWorkletLifecycle(code)), map: null };
    } };
}
