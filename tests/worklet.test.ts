import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
// @ts-expect-error The same JS transform runs in Vite and these lifecycle tests.
import { patchPausePosition, patchWorkletLifecycle } from '../scripts/alphatab-worklet-patch.mjs';

const source = await readFile(new URL('../backend/licenses/alphaTab-worklet-source.txt', import.meta.url), 'utf8');
const original = source.slice(source.indexOf('class AlphaSynthAudioWorkletOutput extends ')).trimEnd();

function fixture(code: string) {
  const pending: Array<() => void> = [], worklets: object[] = [], sources: any[] = [];
  const context = { createBufferSource() {
    const node = { started: false, stopped: false, connections: [] as object[],
      start() { assert.equal(this.started,false); this.started=true; },
      stop() { if (!this.started) throw new Error('stop before start'); this.stopped=true; },
      connect(destination: object) { this.connections.push(destination); }, disconnect() {} };
    sources.push(node); return node;
  }, destination: {} };
  class Base {
    context = context; source: any = null;
    play() { this.source=context.createBufferSource(); }
    pause() { if(this.source) { this.source.stop(); this.source.disconnect(); } this.source=null; }
    onSamplesPlayed() {} onSampleRequest() {}
  }
  const facade = { createAlphaSynthAudioWorklet() { return new Promise<void>(resolve => pending.push(resolve)); } };
  class Worklet {
    port={ addEventListener() {},removeEventListener() {},start() {},postMessage() {} };
    constructor() { worklets.push(this); } connect() {} disconnect() {}
  }
  const Output = new Function('AlphaSynthWebAudioOutputBase','BrowserUiFacade','AudioWorkletNode','Logger','Environment',
    `${code}; return AlphaSynthAudioWorkletOutput;`)(Base,facade,Worklet,{error() {}},{prepareForPostMessage: (v: unknown)=>v});
  return { output:new Output({}),pending,worklets,sources };
}

test('pending native Worklet start can be stopped without creating a stale node', async () => {
  const before=fixture(original); before.output.play();
  assert.throws(()=>before.output.pause(),/stop before start/, 'The pinned upstream code must reproduce this race');
  const after=fixture(patchWorkletLifecycle(original)); after.output.play();
  after.output.pause(); after.pending[0](); await Promise.resolve();
  assert.equal(after.sources[0].stopped,true);
  assert.equal(after.worklets.length,0);
});

test('a canceled start cannot attach to a later seek or resurrect audio after destroy', async () => {
  const {output,pending,worklets,sources}=fixture(patchWorkletLifecycle(original));
  output.play(); output.pause(); output.play();
  pending[1](); await Promise.resolve();
  assert.equal(worklets.length,1);
  pending[0](); await Promise.resolve();
  assert.equal(worklets.length,1);
  assert.equal(sources[0].connections.length,0);
  assert.equal(sources[1].connections[0],worklets[0]);
  output.pause(); output.play(); output.pause(); output.context=null;
  pending[2](); await Promise.resolve();
  assert.equal(worklets.length,1);
});

const pauseSource = await readFile(new URL('../backend/licenses/alphaTab-pause-source.txt', import.meta.url), 'utf8');
const pauseClasses = pauseSource.slice(pauseSource.indexOf('class AlphaSynthBase '));
function pauseFixture(code: string, main = true) {
  const events: Array<[string, unknown?]> = [];
  const { Synth, Api } = new Function('PlayerState', 'PlayerStateChangedEventArgs', 'Logger', 'SynthConstants',
    `${code}; return { Synth: AlphaSynthBase, Api: AlphaTabApiBase };`)(
      { Paused: 0, Playing: 1 }, class { constructor(public state: number, public stopped: boolean) {} },
      { debug() {} }, { AudioChannels: 2 });
  const synth = Object.assign(new Synth(), {
    state: 1, _isMidiLoaded: true, _timePosition: 1080, _notPlayedSamples: 4096,
    sequencer: { isPlayingMain: main, currentTime: 1900 },
    output: { pause() { events.push(['discard queued PCM']); } },
    synthesizer: { outSampleRate: 48000, noteOffAll() { events.push(['release voices']); } },
    stateChanged: { trigger() { events.push(['paused']); } },
    updateTimePosition(time: number) { this._timePosition = time; events.push(['position', time]); },
    checkForFinish() { events.push(['finish check']); },
  });
  Object.defineProperty(synth, 'timePosition', { set(value: number) {
    this.sequencer.currentTime = value;
    this._notPlayedSamples = 0;
    events.push(['seek audio', value]);
  } });
  const api = Object.assign(new Api(), {
    _isDestroyed: false, _currentBeat: { beat: {} },
    _tickCache: { getBeatStart() { return 1920; } },
    scrollToCursor() { events.push(['scroll']); },
    uiFacade: { triggerEvent() { events.push(['state event']); } },
  });
  api._player = new Proxy({}, { set(_target, key, value) { events.push([`API seek ${String(key)}`, value]); return true; } });
  return { synth, api, events };
}

test('pause restores the audio clock before acknowledgement instead of snapping to a beat', () => {
  const before = pauseFixture(pauseClasses);
  before.synth.pause(); before.api._onPlayerStateChanged({ state: 0, stopped: false });
  assert.equal(before.synth.sequencer.currentTime, 1900, 'Upstream leaves generation ahead of discarded PCM');
  assert.ok(before.events.some(([event, value]) => event === 'API seek tickPosition' && value === 1920),
    'The pinned upstream code must reproduce the separate beat-start seek');

  const after = pauseFixture(patchPausePosition(pauseClasses));
  after.synth.pause(); after.api._onPlayerStateChanged({ state: 0, stopped: false });
  assert.equal(after.synth.sequencer.currentTime, 1080, 'Resume must synthesize from the played position');
  assert.deepEqual(after.events, [
    ['discard queued PCM'], ['release voices'], ['seek audio', 1080], ['paused'], ['scroll'], ['state event'],
  ]);
});

test('late Worklet frames cannot advance a paused or stopped audio clock', () => {
  const { synth, events } = pauseFixture(patchPausePosition(pauseClasses));
  synth.pause(); const pauseEvents = events.length;
  synth._onSamplesPlayed(128);
  assert.equal(synth._timePosition, 1080);
  assert.equal(synth._notPlayedSamples, 0);
  assert.equal(events.length, pauseEvents);
  synth.state = 1; synth._onSamplesPlayed(128);
  assert.ok(Math.abs(synth._timePosition - (1080 + 128 / 48)) < 1e-8, 'Playing resumes the PCM clock normally');
});

test('pausing count-in leaves the main-score cursor intact and stop does not seek again', () => {
  const { synth, api, events } = pauseFixture(patchPausePosition(pauseClasses), false);
  synth.pause();
  assert.equal(synth.sequencer.currentTime, 1900);
  assert.equal(events.some(([event]) => event === 'seek audio'), false, 'Count-in time is not a main-score position');
  api._onPlayerStateChanged({ state: 0, stopped: true });
  assert.equal(events.some(([event]) => event.startsWith('API seek')), false);
});

test('pause reconstruction renders held samples through their envelope instead of killing them', () => {
  const build = (code: string, restore: boolean) => {
    const Sequencer = new Function('Logger', 'SynthConstants',
      `${code}; return MidiFileSequencer;`)({ debug() {} }, { MicroBufferSize: 64, AudioChannels: 2 });
    let voice: { frames: number } | null = null, dispatched = false, rendered = 0;
    const sequencer = Object.assign(new Sequencer(), {
      _mainState: { currentTime: 0 }, isPlayingMain: true, playbackSpeed: 1, _restorePausedVoices: restore,
      _synthesizer: { outSampleRate: 1000,
        synthesizeSilent() { voice = null; },
        synthesize(buffer: Float32Array, _offset: number, frames: number) {
          assert.equal(buffer.length, 128);
          if (voice) voice.frames += frames;
          rendered += frames;
        },
      },
      _fillMidiEventQueueLimited(remaining: number) {
        this._mainState.currentTime += Math.min(64, remaining);
        if (dispatched) return false;
        dispatched = true; voice = { frames: 0 }; return true;
      },
    });
    sequencer._mainSilentProcess(1100);
    return { voice, rendered, time: sequencer._mainState.currentTime };
  };
  assert.equal(build(pauseClasses, true).voice, null, 'The pinned upstream silent seek kills the held voice');
  const restored = build(patchPausePosition(pauseClasses), true);
  assert.deepEqual(restored, { voice: { frames: 1100 }, rendered: 1100, time: 1100 },
    'A pause must recover both the note and its elapsed sample/envelope position');
  assert.equal(build(patchPausePosition(pauseClasses), false).voice, null, 'Ordinary fast seeks retain native behavior');
});

test('pause patch verifies both distributed excerpts and the installed alphaTab methods', async () => {
  const installed = await readFile(new URL('../node_modules/@coderline/alphatab/dist/alphaTab.core.mjs', import.meta.url), 'utf8');
  assert.doesNotThrow(() => patchPausePosition(installed));
  assert.throws(() => patchPausePosition(pauseClasses.replace('this.output.pause();', 'this.output.pause(123);')),
    /AlphaSynthBase.pause changed; review the pause fix/);
});

function continuousFixture(code: string) {
  const { Synth, Sequencer } = new Function('PlayerState', 'PlayerStateChangedEventArgs', 'Logger', 'SynthConstants',
    `${code}; return { Synth: AlphaSynthBase, Sequencer: MidiFileSequencer };`)(
      { Paused: 0, Playing: 1 }, class {}, { debug() {} }, { MicroBufferSize: 64, AudioChannels: 2 });
  let held: { frames: number } | null = { frames: 2000 };
  const calls: string[] = [];
  const audio = { outSampleRate: 1000, activeVoiceCount: 1, metronomeVolume: 0,
    noteOffAll() { held = null; }, resetSoft() { held = null; }, setupMetronomeChannel() {},
    synthesizeSilent() { held = null; },
    synthesize(_buffer: Float32Array, _offset: number, frames: number) { if (held) held.frames += frames; },
  };
  const sequencer = Object.assign(new Sequencer(), {
    _synthesizer: audio, _mainState: { currentTime: 2000, eventIndex: 1,
      tempoChanges: [{ bpm: 60 }], syncPoints: [], currentTempo: 60 },
    isPlayingMain: true, isPlayingCountIn: false, mainPlaybackRange: null, playbackSpeed: 1, currentEndTick: 3840,
    _fillMidiEventQueueLimited(remaining: number) {
      const elapsed = Math.min(64 * this.playbackSpeed, remaining);
      this._mainState.currentTime += elapsed;
      if (this._mainState.eventIndex) return false;
      this._mainState.eventIndex = 1; held = { frames: 0 }; return true;
    },
    resetCountIn() { this.isPlayingCountIn = false; this.isPlayingMain = true; },
  });
  Object.defineProperty(sequencer, 'currentTime', { get() { return this._mainState.currentTime / this.playbackSpeed; } });
  const synth = Object.assign(new Synth(), { state: 1, _isMidiLoaded: true, _timePosition: 1100,
    _tickPosition: 1056, _notPlayedSamples: 4096, sequencer, synthesizer: audio,
    output: { pause() {}, resetSamples() { calls.push('discard PCM'); } },
    stateChanged: { trigger() {} }, _playInternal() { calls.push('play'); },
    updateTimePosition(time: number) { this._timePosition = time; calls.push('position'); },
  });
  Object.defineProperty(synth, 'timePosition', { get() { return this._timePosition; }, set(value: number) {
    calls.push('seek'); sequencer.mainSeek(value); synth.updateTimePosition(value, true);
    if (sequencer.isPlayingMain) { synth._notPlayedSamples = 0; synth.output.resetSamples(); }
  } });
  return { synth, sequencer, calls, heldFrames: () => held?.frames,
    playedTo(scoreTime: number) {
      synth._timePosition = scoreTime / sequencer.playbackSpeed;
      // Simulate MIDI/PCM generation ahead of the already played audio.
      sequencer._mainState.currentTime = scoreTime + 2000 * sequencer.playbackSpeed;
      held = { frames: 999999 };
    } };
}

test('live speed changes keep the played tick and sample age through mixed-rate history', () => {
  const before = continuousFixture(pauseClasses);
  before.synth.updatePlaybackSpeed(.5);
  assert.equal(before.heldFrames(), undefined, 'The original live-speed seek kills the held voice');

  const after = continuousFixture(patchPausePosition(pauseClasses));
  after.synth.updatePlaybackSpeed(.5);
  assert.equal(after.heldFrames(), 1100, 'The first change preserves 1100ms already consumed at 100%');
  assert.equal(after.synth.timePosition * after.sequencer.playbackSpeed, 1100);
  after.playedTo(1500); after.synth.updatePlaybackSpeed(1.25);
  assert.equal(after.heldFrames(), 1900, '1100ms at 100% then 400 musical ms at 50% = 1900 sample ms');
  after.playedTo(2000); after.synth.updatePlaybackSpeed(.75);
  assert.equal(after.heldFrames(), 2300, 'The third change must not reinterpret the first two rates');
  assert.equal(after.synth.timePosition * after.sequencer.playbackSpeed, 2000);
  after.playedTo(2150); after.synth.pause();
  assert.equal(after.heldFrames(), 2500, 'Pause uses the same elapsed rate history');
  assert.equal(after.sequencer.playbackSpeed, .75, 'Historical reconstruction restores the outgoing playback rate');
});

test('unchanged speed is a no-op and explicit seeks clear historical rates', () => {
  const after = continuousFixture(patchPausePosition(pauseClasses));
  after.synth.updatePlaybackSpeed(1);
  assert.deepEqual(after.calls, []);
  after.synth.updatePlaybackSpeed(.5); after.playedTo(1500); after.synth.updatePlaybackSpeed(1.25);
  after.sequencer.mainSeek(0);
  assert.deepEqual(after.sequencer._continuousVoiceSpeeds, [{ time: 0, speed: 1.25 }],
    'A manual jump or loop starts a new pass at the selected rate');
  after.sequencer.mainSeek(1100);
  assert.equal(after.heldFrames(), undefined, 'Ordinary fast manual seek keeps its native semantics');
});

test('count-in does not move the paused main cursor and restores its sustained voice after the clicks', () => {
  const after = continuousFixture(patchPausePosition(pauseClasses));
  after.synth.updatePlaybackSpeed(.5); after.playedTo(1500); after.synth.updatePlaybackSpeed(1.25);
  after.synth.pause();
  after.sequencer.isPlayingMain = false; after.sequencer.isPlayingCountIn = true;
  after.synth._timePosition = 400; after.synth.updatePlaybackSpeed(.75);
  assert.equal(after.sequencer._mainState.currentTime, 1500, 'Changing count-in tempo must not seek the main score');
  after.synth._tickPosition = 3840; after.synth._notPlayedSamples = 0;
  after.synth.checkForFinish();
  assert.equal(after.heldFrames(), 1900, 'Count-in time does not age a paused guitar sample');
  assert.equal(after.synth.timePosition * after.sequencer.playbackSpeed, 1500);
  assert.equal(after.sequencer._restorePausedVoices, false);
});
