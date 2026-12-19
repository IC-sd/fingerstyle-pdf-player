import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { cp, mkdir, mkdtemp, readFile, readdir, writeFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';
import { midi } from '@coderline/alphatab';
import { _electron as electron } from 'playwright';
import { prepareAudition } from '../src/audition.ts';
import { buildScore } from '../src/music.ts';
import { buildGuitarMidi as render } from '../src/guitar-audio.ts';

const buildGuitarMidi = score => render(score, undefined, true);

const output = path.resolve('test-results/score-playback');
const appRoot = path.resolve('release/弦间/resources/app');
const executablePath = path.resolve('release/弦间/弦间.exe');
const corpus = 'D:/yingyong/吉他';
const digest = async file => createHash('sha256').update(await readFile(file)).digest('hex');
await mkdir(output, { recursive: true });
const run = await mkdtemp(path.join(output, 'desktop-'));
const libraryDir = process.env.GUITAR_PLAYBACK_LIBRARY || path.join(run, 'library');
const { Library } = createRequire(import.meta.url)(path.join(appRoot, 'electron/library.cjs'));
const library = new Library(appRoot, libraryDir);
await library.init();
const cache = path.resolve('test-results/playback-corpus/final-cache/.ocr');
try { if (!process.env.GUITAR_PLAYBACK_LIBRARY) await cp(cache, path.join(libraryDir, '.ocr'), { recursive: true }); }
catch (error) { if (error.code !== 'ENOENT') throw error; }
process.env.GUITAR_PYTHON = 'Z:/missing-python/python.exe';
const names = await readdir(corpus);
const docs = [];
const report = {
  version: JSON.parse(await readFile(path.join(appRoot, 'package.json'), 'utf8')).version,
  workerSha256: await digest(path.join(appRoot, 'backend/recognizer/recognizer.exe')),
  frontendSha256: await digest(path.join(appRoot, 'dist/index.html')),
  files: [],
};
for (const fragment of ['Call You Tonight', 'Silence', 'House', '晴天', 'Mr. Broken Heart', 'Sincerely', '愿与愁', '静悄悄', '撒野', '拼凑的断音', '打上花火', 'Insomnia失眠症', '诀别书', 'Fractures', 'The Way I Still Love You', 'Cry For Me', '老人と海', '追逐水星', 'Amnesia']) {
  const name = names.find(n => n.endsWith('.pdf') && n.includes(fragment));
  assert.ok(name, fragment);
  const file = path.join(corpus, name);
  const sha256 = await digest(file);
  const { document: doc } = await library.importPdf(file);
  assert.equal(doc.id, sha256);
  assert.equal(await digest(file), sha256);
  assert.equal(doc.recognizer, 'tab-omr-1.21');
  const playback = prepareAudition(doc, doc.measures);
  assert.equal(playback.error, '');
  const auditionBar = number => {
    const score = buildScore(playback.document, [playback.measures[number-1]]);
    const events = buildGuitarMidi(score).events;
    const attacks = events.filter(e=>e instanceof midi.NoteOnEvent);
    return { ticks:score.masterBars[0].calculateDuration(), attacks, events };
  };
  // A standalone practice bar and the same passage in a full performance
  // must play the same attacks. Continuous slides round at absolute ticks.
  const comparePlayback = numbers => {
    const score = buildScore(playback.document, playback.measures);
    const full = buildGuitarMidi(score);
    let attacks = 0, bends = 0;
    for (const number of numbers) {
      const solo = buildGuitarMidi(buildScore(playback.document, [playback.measures[number-1]]));
      const bar = score.masterBars[number-1];
      const duration = bar.calculateDuration();
      const events = (file, start, type) => {
        const offset = start + file.tickShift;
        return file.events.filter(e=>e instanceof type && e.tick>=offset && e.tick<offset+duration
          && (type===midi.NoteOnEvent || e.value!==0x80000000))
          .map(e=>[e.tick-offset,e.track,e.noteKey,e.value])
          .sort((a,b)=>a[0]-b[0] || a[1]-b[1] || a[2]-b[2]);
      };
      const on = events(solo,0,midi.NoteOnEvent);
      assert.deepEqual(events(full,bar.start,midi.NoteOnEvent), on, name+' '+number);
      attacks += on.length;
      const isolated = events(solo,0,midi.NoteBendEvent);
      const joined = events(full,bar.start,midi.NoteBendEvent);
      assert.deepEqual(joined.map(e=>e.slice(1)), isolated.map(e=>e.slice(1)));
      assert.ok(joined.every((e,i)=>Math.abs(e[0]-isolated[i][0])<=1));
      bends += joined.length;
    }
    return { attacks, bends };
  };
  if (fragment === 'Cry For Me') {
    const { attacks, events } = auditionBar(66);
    const taps = attacks.filter(e=>e.channel===9 && e.noteKey===43).map(e=>e.tick);
    assert.deepEqual(taps, [0,480,1920,2400]);
    const bends = events.filter(e=>e instanceof midi.NoteBendEvent && e.track===1 && e.noteKey===69);
    const peak = Math.max(...bends.map(e=>e.value));
    assert.equal(peak, 0x88000000);
    assert.equal(bends.at(-1).value, 0x80000000);
    report.halfBend = { taps, peak, continuous:comparePlayback([66]) };
  }
  if (fragment === '老人と海') {
    const { attacks } = auditionBar(30);
    const sweep = attacks.filter(e=>e.tick<480 && e.track<6).map(e=>[e.tick,e.noteKey]);
    assert.deepEqual(sweep, [[0,53],[20,60],[40,64]]);
    const harmonic = attacks.filter(e=>e.tick===2880).map(e=>e.noteKey).sort((a,b)=>a-b);
    assert.deepEqual(harmonic, [38,67,72,77]);
    report.tappedChord = { sweep, harmonic, continuous:comparePlayback([30]) };
  }
  if (fragment === '追逐水星') {
    const { attacks } = auditionBar(44);
    const treble = attacks.filter(e=>e.track===1).map(e=>[e.tick,e.noteKey]);
    assert.deepEqual(treble, [[60,73],[1080,73],[3000,67]]);
    assert.equal(attacks.length,12);
    report.waves = { treble, continuous:comparePlayback([44]) };
  }
  if (fragment === 'Amnesia') {
    const { attacks } = auditionBar(17);
    const tapped = attacks.filter(e=>e.track<6 && e.noteVelocity<64).map(e=>e.tick);
    assert.deepEqual(tapped, [0,480,1920,2400]);
    assert.equal(attacks.find(e=>e.tick===960).noteKey,82);
    assert.equal(attacks.filter(e=>e.channel===9).length,7);
    report.tapping = { tapped, continuous:comparePlayback([17]) };
  }
  if (fragment === 'Mr. Broken Heart') {
    assert.deepEqual(playback.estimated, []);
    const breaks = [];
    for (const number of [65,66,67,68]) {
      const { ticks, attacks, events } = auditionBar(number);
      assert.equal(ticks, 3840);
      const drums = attacks.filter(a=>a.channel===9).map(a=>[a.tick,a.noteKey]);
      assert.deepEqual(drums, [[0,43],[480,38],[960,38],[1440,38],[2160,43],[2400,43],[2880,38]]);
      const brushes = attacks.filter(a=>a.channel!==9).map(a=>[a.tick,a.track]);
      assert.deepEqual(brushes, [[720,5],[740,4],[760,3],[1680,3],[1700,4],[1720,5]]);
      const stops = events.filter(e=>e instanceof midi.NoteOffEvent && e.channel!==9);
      assert.deepEqual(stops.map(e=>[e.tick,e.track]), brushes.map(([t,s])=>[t+50,s]));
      breaks.push({ number, drums, brushes });
    }
    report.broken = { breaks, continuous:comparePlayback(breaks.map(b=>b.number)) };
  }
  if (fragment === 'The Way I Still Love You') {
    assert.deepEqual(playback.estimated, []);
    const neutral = 0x80000000;
    const positions = events => events.map(a=>[a.tick,a.noteKey]);
    for (const number of [10,33]) {
      const { ticks, attacks, events } = auditionBar(number);
      assert.equal(ticks, 3840);
      assert.deepEqual(positions(attacks.filter(a=>a.track===2 && a.tick>=2760 && a.tick<3300)),
        [[2760,58],[2880,60]]);
      assert.ok(events.some(e=>e instanceof midi.NoteBendEvent && e.track===2 &&
        e.tick>=2760 && e.tick<2880 && e.value>neutral));
      if (number===33) assert.ok(events.some(e=>e instanceof midi.NoteBendEvent &&
        e.track===3 && e.tick>=3360 && e.value<neutral));
    }
    const repeated = positions(auditionBar(12).attacks.filter(a=>a.track===3));
    assert.deepEqual(repeated, [[2160,70],[2400,70],[2640,70]]);
    const split = auditionBar(21).attacks;
    assert.deepEqual(positions(split.filter(a=>a.track===4 && a.tick>0)), [[960,46],[1200,49]]);
    assert.deepEqual(split.filter(a=>a.channel===9).map(a=>a.tick), [0,720,1920,2640]);
    const held = auditionBar(36);
    assert.deepEqual(held.attacks.filter(a=>a.tick===2400).map(a=>[a.channel,a.noteKey]), [[9,43]]);
    const release = held.events.find(e=>e instanceof midi.NoteOffEvent && e.track===3 && e.noteKey===70);
    assert.equal(release.tick, 2640);
    const ending = positions(auditionBar(72).attacks.slice(-3));
    assert.deepEqual(ending, [[2880,68],[3360,70],[3600,72]]);
    report.way = { repeated, releaseTick:release.tick, ending, continuous:comparePlayback([10,12,21,33,36,72]) };
  }
  if (fragment === '诀别书') {
    assert.deepEqual(playback.estimated, []);
    assert.deepEqual(doc.tuning, [62,60,55,48,40,33]);
    assert.deepEqual([doc.measures[18].tempo, doc.measures[63].tempo], [110,100]);
    const pull = auditionBar(18);
    assert.equal(pull.ticks, 3840);
    assert.deepEqual(pull.attacks.map(a=>[a.tick,a.noteKey]), [[0,76],[120,74]]);
    const first = auditionBar(19);
    const endOn = track => first.events.find(e=>e instanceof midi.NoteOffEvent && e.track===track).tick;
    const bassEnd = endOn(4), melodyEnd = endOn(2);
    assert.ok(bassEnd > 0 && bassEnd < 480 && melodyEnd > 960);
    const triplet = auditionBar(40);
    const tripletTicks = [...new Set(triplet.attacks.filter(a=>a.tick>=1920).map(a=>a.tick))];
    assert.equal(triplet.ticks, 3840);
    assert.deepEqual(tripletTicks, [1920,2560,3200]);
    for (const number of [48,49]) {
      const held = auditionBar(number);
      assert.equal(held.ticks, 3840);
      assert.deepEqual([...new Set(held.attacks.filter(a=>a.tick>=960 && a.tick<2400).map(a=>a.tick))], [1440]);
    }
    const arpeggio = auditionBar(67).attacks.map(a=>[a.tick,a.noteKey]);
    assert.deepEqual(arpeggio, [[0,38],[60,57],[120,62]]);
    const harmonic = auditionBar(71).attacks;
    assert.deepEqual(harmonic.map(a=>a.noteKey), [72]);
    report.farewell = { tripletTicks, arpeggio, harmonicKey:harmonic[0].noteKey, bassEnd, melodyEnd };
  }
  if (fragment === 'Fractures') {
    assert.deepEqual(playback.estimated, []);
    const ornaments = [21,23,61,63];
    const neutral = 0x80000000;
    for (const number of ornaments) {
      const phrase = auditionBar(number);
      assert.equal(phrase.ticks, 3840);
      const turns = phrase.attacks.filter(a=>a.track===1 && a.tick>=2790 && a.tick<=2880);
      assert.deepEqual(turns.map(a=>[a.tick,a.noteKey]), [[2790,68],[2820,69],[2850,68],[2880,66]]);
      const bends = phrase.events.filter(e=>e instanceof midi.NoteBendEvent);
      for (const track of [0,2]) assert.ok(bends.some(e=>e.track===track && e.tick<240 && e.value<neutral));
      assert.ok(bends.some(e=>e.track===1 && e.tick>=2790 && e.tick<2820 && e.value>neutral));
      assert.ok(bends.some(e=>e.track===1 && e.tick>=2820 && e.tick<2850 && e.value<neutral));
    }
    const slideBars = [20,22,60,62];
    for (const number of slideBars) {
      const pair = auditionBar(number);
      if (number===20 || number===60)
        assert.deepEqual(pair.attacks.filter(a=>a.tick===0).map(a=>a.noteKey).sort((a,b)=>a-b), [52,80]);
      assert.deepEqual(pair.attacks.filter(a=>a.tick>=2880).map(a=>[a.tick,a.noteKey]),
        [[2880,73],[2880,64],[3360,75],[3360,66]]);
      for (const track of [0,2]) assert.ok(pair.events.some(e=>e instanceof midi.NoteBendEvent &&
        e.track===track && e.tick>=2880 && e.tick<3360 && e.value>neutral));
    }
    const exit = auditionBar(22);
    const falls = [3,5].map(track=>exit.events.filter(e=>e instanceof midi.NoteBendEvent &&
      e.track===track && e.tick>=1920 && e.tick<2880 && e.value<neutral).length);
    assert.ok(falls.every(count=>count>2));
    const tied = auditionBar(33).attacks.filter(a=>a.tick===720 || a.tick===1920);
    assert.deepEqual(tied.map(a=>[a.tick,a.channel,a.noteKey]), [[720,9,43]]);
    const ending = auditionBar(72);
    assert.equal(ending.ticks, 3840);
    assert.deepEqual(ending.attacks.filter(a=>a.tick>=1920).map(a=>a.tick), [2160,2400,2640,3120]);
    report.fractures = { ornaments, slideBars, falls, drumOnlyTick:tied[0].tick };
  }
  if (fragment === 'Insomnia失眠症') {
    assert.deepEqual(playback.estimated, []);
    const intro = auditionBar(1);
    assert.deepEqual(intro.attacks.map(a=>a.noteKey),[47,59,65,66,47,59,65,66]);
    assert.ok(intro.attacks[2].noteVelocity < intro.attacks[3].noteVelocity);
    const pair = auditionBar(3);
    const slides = [1,3].map(track=>pair.events.filter(e=>e instanceof midi.NoteBendEvent &&
      e.track===track && e.tick>=2880 && e.tick<3360));
    assert.ok(slides.every(group=>group.length>2));
    assert.ok(slides[0].at(-1).value > slides[0][0].value && slides[1].at(-1).value < slides[1][0].value);
    const hold = auditionBar(84);
    assert.deepEqual(hold.attacks.filter(a=>a.track===1).map(a=>a.tick),[480,2880,3360]);
    const ending = auditionBar(105);
    assert.equal(ending.ticks,3840);
    const arpeggio = ending.attacks.map(a=>[a.tick,a.noteKey]);
    assert.deepEqual(arpeggio,[[0,47],[30,51],[60,54],[90,59],[120,65]]);
    report.insomnia = { arpeggio, slideEvents: slides.map(group=>group.length), tapVelocity:intro.attacks[2].noteVelocity };
  }
  if (fragment === 'Sincerely') {
    const section = buildScore(playback.document, playback.measures.slice(6,9));
    assert.deepEqual(section.tracks[0].staves[0].bars.map(b => b.staff.capo), [5,2,2]);
    assert.equal(playback.estimated.length,0);
  }
  if (fragment === '愿与愁') {
    const held = doc.measures[59].beats[0];
    assert.equal(held.duration,4);
    assert.equal(held.notes[0].tie,true);
  }
  if (fragment === '拼凑的断音' || fragment === '打上花火') {
    assert.deepEqual(playback.estimated, []);
    const joint = fragment === '拼凑的断音';
    const number = joint ? 29 : 27;
    const score = buildScore(playback.document, [playback.measures[number-1]]);
    const events = buildGuitarMidi(score).events;
    const attacks = events.filter(e => e instanceof midi.NoteOnEvent);
    if (joint) {
      // Full holds on columns 2 and 6, only the bass changes on column 4.
      const held = attacks.filter(e => [480,1440,2400].includes(e.tick));
      assert.deepEqual(held.map(e => [e.tick,e.channel,e.noteKey]), [[1440,8,51]]);
      report.jointHold = { number, bassOnlyTick: held[0].tick };
    } else {
      const high = attacks.filter(e => e.channel === 0 && e.tick >= 1680 && e.tick <= 2400);
      assert.deepEqual(high.map(e => [e.tick,e.noteKey]), [[1680,73],[2280,73],[2400,75]]);
      const bends = events.filter(e => e instanceof midi.NoteBendEvent && e.noteKey===73 && e.tick >= 2280 && e.tick <= 2400);
      assert.ok(bends.length > 2 && bends[0].value < bends.at(-1).value);
      report.fireworksSlide = { number, pitchBendEvents: bends.length };
    }
  }
  if (fragment === '静悄悄') {
    assert.deepEqual(doc.tuning,[63,58,53,51,43,36]);
    assert.deepEqual(playback.estimated, []);
    const held = auditionBar(6);
    assert.deepEqual(held.attacks.filter(a=>a.track===2 && a.tick<=480).map(a=>[a.tick,a.noteKey]),[[0,58],[480,61]]);
    const slide = held.events.filter(e=>e instanceof midi.NoteBendEvent && e.track===2 && e.tick<480);
    assert.ok(slide.length>2 && slide[0].value < slide.at(-1).value);
    const sweep = auditionBar(13).attacks.filter(a=>a.tick>=2160 && a.tick<2400);
    assert.deepEqual(sweep.filter(a=>a.channel!==9).map(a=>[a.tick,a.noteKey]),[[2160,49],[2173,56],[2186,59],[2199,65]]);
    assert.deepEqual(sweep.filter(a=>a.channel===9).map(a=>[a.tick,a.noteKey]),[[2160,43]]);
    const breakBar = auditionBar(22).attacks;
    const drums = breakBar.filter(a=>a.channel===9).map(a=>[a.tick,a.noteKey]);
    assert.deepEqual(drums,[[0,43],[480,38],[720,38],[960,43],[1440,38],[1680,43],[2160,43],[2640,43],[2880,38]]);
    assert.deepEqual(breakBar.filter(a=>a.channel!==9).map(a=>a.tick),[3360,3600]);
    report.quiet = { drums, tiedSlideEvents:slide.length, simultaneousHits:sweep.length };
  }
  if (fragment === 'Silence') {
    assert.deepEqual(playback.estimated, []);
    const pair = auditionBar(24);
    assert.deepEqual(pair.attacks.map(a=>[a.tick,a.noteKey]),[[0,42],[480,69],[2880,73],[2880,64],[3360,71],[3360,62]]);
    const slides = [1,3].map(track=>pair.events.filter(e=>e instanceof midi.NoteBendEvent &&
      e.track===track && e.tick>=2880 && e.tick<3360));
    assert.ok(slides.every(group=>group.length>2 && group.at(-1).value < group[0].value));
    const ties = auditionBar(25).attacks.filter(a=>[720,2400].includes(a.tick));
    assert.deepEqual(ties.map(a=>[a.channel,a.noteKey]),[[9,43],[9,43]]);
    for (const number of [32,68]) {
      const group = auditionBar(number);
      assert.equal(group.ticks,3840);
      assert.deepEqual(group.attacks.slice(-3).map(a=>a.tick),[2880,3200,3520]);
    }
    report.silence = { slideEvents:slides.map(group=>group.length), tripletBars:[32,68], drumOnlyTicks:ties.map(a=>a.tick) };
  }
  if (fragment === '撒野') assert.deepEqual(doc.measures[46].beats.map(b => b.duration), Array(12).fill(1/3));
  if (fragment === 'Call You Tonight') {
    assert.deepEqual(playback.estimated, []);
    const phrase = auditionBar(7).attacks.filter(a=>a.track===1).slice(0,3);
    assert.deepEqual(phrase.map(a=>[a.tick,a.noteKey]),[[0,63],[240,61],[480,63]]);
    assert.ok(phrase[0].noteVelocity > phrase[1].noteVelocity && phrase[1].noteVelocity === phrase[2].noteVelocity);
    const harmonic = auditionBar(82).attacks.filter(a=>a.track===1);
    assert.deepEqual(harmonic.map(a=>[a.tick,a.noteKey]),[[1440,60],[2400,61],[2880,77]]);
    const ending = auditionBar(105);
    assert.equal(ending.ticks,240);
    assert.deepEqual(ending.attacks.map(a=>a.noteKey),[58]);
    report.tonight = { endingTicks:ending.ticks, harmonicKey:harmonic.at(-1).noteKey, velocities:phrase.map(a=>a.noteVelocity) };
    const score = buildScore(playback.document, playback.measures.slice(0, 3));
    assert.deepEqual(score.masterBars.map(b => b.calculateDuration()), [1920,3840,3840]);
    const events = buildGuitarMidi(score).events;
    const attacks = events.filter(e => e instanceof midi.NoteOnEvent);
    const secondString = attacks.filter(e => e.channel === 2 && e.tick >= 4320 && e.tick < 4800);
    // At 4560 the printed sixteenth sustains the earlier fret. The following
    // grace starts just before the main attack on the fourth beat.
    assert.deepEqual(secondString.map(e => [e.tick, e.noteKey]), [[4320,61],[4680,60]]);
    const slide = events.filter(e => e.channel === 2 && e.noteKey === 63 && e instanceof midi.NoteBendEvent && e.tick >= 9000 && e.tick <= 9120);
    assert.ok(slide.length > 2 && slide[0].value < slide.at(-1).value);
    assert.ok(slide.every((e,i) => i === 0 || e.value >= slide[i-1].value));
    assert.deepEqual(attacks.filter(e => e.channel === 2 && e.tick >= 9000).map(e => [e.tick,e.noteKey]), [[9000,63],[9120,65]]);
    report.slide = { measure: 3, string: 2, fromFret: 3, toFret: 5, pitchBendEvents: slide.length };
    report.opening = { pickupTicks: 1920, firstFullBarTicks: 3840,
      attacksOnSecondString: secondString.map(e => [e.tick, e.noteKey]), tiedTick: 4560 };
  }
  report.files.push({ name, sha256, measures: doc.measures.length, estimated: playback.estimated });
  docs.push(doc);
  console.log(name, doc.measures.length, playback.estimated.length);
}

// Keep the review workflow covered even when every original bar is playable.
// Only the isolated GUI copy contains a missing duration, outside the audio ranges.
let guiDir = libraryDir;
if (report.files.every(f=>!f.estimated.length)) {
  guiDir = path.join(run, 'gui');
  await mkdir(guiDir);
  for (const doc of docs) {
    await cp(path.join(libraryDir, doc.id+'.pdf'), path.join(guiDir, doc.id+'.pdf'));
    if (doc.name.includes('House')) {
      const bar = doc.measures[10];
      bar.beats.find(b=>!b.grace).duration = 0;
      assert.deepEqual(prepareAudition(doc, doc.measures).estimated, [bar.number]);
      report.reviewFixture = { name:doc.name, bar:bar.number };
    }
    await writeFile(path.join(guiDir, doc.id+'.json'), JSON.stringify(doc));
  }
}
const env = { ...process.env, GUITAR_DATA_DIR: path.join(run, 'settings'), GUITAR_LIBRARY_DIR: guiDir };
delete env.ELECTRON_RUN_AS_NODE;
delete env.GUITAR_DEV_URL;
const app = await electron.launch({ executablePath, env, timeout: 45000 });
try {
  assert.equal(await app.evaluate(({ app }) => app.isPackaged), true);
  const page = await app.firstWindow();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const button = name => page.getByRole('button', { name, exact: true });
  async function checkAudio(range) {
    let audible = false;
    for (let attempt = 0; attempt < 30 && !audible; attempt++) {
      audible = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].webContents.isCurrentlyAudible());
      if (!audible) await page.waitForTimeout(100);
    }
    assert.ok(audible, range);
  }
  for (const [index, doc] of docs.entries()) {
    if (index) await button('乐谱库').click();
    await page.locator('.library-item').filter({ hasText: doc.name }).click();
    await page.getByRole('heading', { name: doc.name, exact: true }).waitFor();
    await page.getByRole('dialog', { name: '正在识谱' }).waitFor({state:'hidden'});
    const settings = page.getByRole('dialog', { name: '乐谱设置' });
    if (!doc.settingsConfirmed) await settings.waitFor();
    if (await settings.count()) await button('关闭设置').click();
    if (await button('练习设置').getAttribute('aria-pressed') === 'false') await button('练习设置').click();
    if (index === 0) {
      const dynamics = page.getByRole('checkbox', { name:'指弹力度', exact:true });
      assert.ok(await dynamics.isChecked());
      await dynamics.uncheck();
      assert.ok(!await dynamics.isChecked());
      await dynamics.check();
      report.fingerstyle = await dynamics.isChecked();
    }
    const end = page.getByRole('spinbutton', { name: '练习终点', exact: true });
    assert.equal(await end.inputValue(), String(doc.measures.length));
    const pending = prepareAudition(doc, doc.measures).estimated;
    if (!report.reviewNavigation && pending.length) {
      const target = pending.at(-1);
      assert.ok(target > 0);
      await button('播放').click();
      const dialog = page.getByRole('dialog', { name: '节奏待核对' });
      await dialog.waitFor();
      assert.equal(await dialog.locator('.review-grid button').count(), pending.length);
      const check = dialog.getByRole('button', { name: '核对第 ' + target + ' 小节', exact:true });
      const reason = prepareAudition(doc,doc.measures).reasons[target];
      assert.ok(reason);
      assert.equal(await check.getAttribute('title'),reason);
      await check.click();
      await page.locator('.measure-overlay[data-measure="' + (target-1) + '"]:focus').waitFor();
      await page.getByText('核对 / 修改音符',{exact:true}).click();
      await page.locator('.timing-draft').getByText(reason,{exact:false}).waitFor();
      const editor = page.getByLabel('小节音符校正',{exact:true});
      const original = await editor.inputValue();
      await button('填入试听时值').click();
      await button('还原识别结果').click();
      assert.equal(await editor.inputValue(),original);
      assert.equal(await end.inputValue(), String(doc.measures.length));
      assert.deepEqual(JSON.parse(await readFile(path.join(guiDir, doc.id+'.json'),'utf8')),doc);
      report.reviewNavigation = {target, bars:pending.length, keptRangeAndOriginal:true};
    }
    const crossCapo = doc.name.includes('Sincerely');
    const triplet = doc.name.includes('撒野');
    const first = crossCapo ? 7 : triplet ? 47 : doc.name.includes('拼凑的断音') ? 29 : doc.name.includes('打上花火') ? 26 : 1;
    const last = index === 0 ? 3 : first + 1;
    if (first > 1) {
      const start = page.getByRole('spinbutton', { name: '练习起点', exact: true });
      await start.fill(String(first)); await start.blur();
    }
    await end.fill(String(last)); await end.blur();
    if (crossCapo) await page.locator('.section-capos').filter({hasText:'第 8 小节换到 2 品'}).waitFor();
    await page.waitForFunction(() => document.querySelector('.play-button')?.disabled === false);
    await button('播放').click();
    const estimated = pending.some(n => n >= first && n <= last);
    if (estimated) await button('按估计节奏播放').click();
    await button('暂停').waitFor();
    await page.waitForFunction(() => document.querySelector('.measure-overlay.playing'));
    await checkAudio(doc.name);
    if (index === 0) await page.waitForFunction(() => document.querySelector('.measure-overlay.playing[data-measure="2"]'));
    if (crossCapo) {
      await page.locator('.measure-overlay.playing[data-measure="7"]').waitFor();
      await page.locator('.score-meta').filter({hasText:'变调夹 2 品'}).waitFor();
      report.capoTransition = true;
    }
    await button('停止').click();
    Object.assign(report.files[index], {first, last, audibleAndHighlighted:true});
    // Exercise the actual corrected phrases as well as the opening.
    const from = [['Call You Tonight',7], ['Insomnia',3], ['静悄悄',13], ['Silence',24], ['诀别书',48], ['Fractures',21],
      ['The Way I Still Love You',10], ['Mr. Broken Heart',65], ['Cry For Me',66],
      ['老人と海',30], ['追逐水星',44], ['Amnesia',17]]
      .find(([title])=>doc.name.includes(title))?.[1];
    if (from) {
      const start = page.getByRole('spinbutton', { name: '练习起点', exact: true });
      await end.fill(String(from+1)); await end.blur();
      await start.fill(String(from)); await start.blur();
      await button('播放').click();
      await page.locator('.measure-overlay.playing[data-measure="'+(from-1)+'"]').waitFor();
      await checkAudio(doc.name+' '+from);
      await page.locator('.measure-overlay.playing[data-measure="'+from+'"]').waitFor();
      await button('停止').click();
      report.files[index].techniqueRange = [from,from+1];
    }
    console.log('Verified audio:', doc.name, first, last);
  }
  assert.deepEqual(errors, []);
} catch (error) {
  const page = await app.firstWindow();
  await page.screenshot({ path:path.join(output,'failure.png') }).catch(() => {});
  throw error;
} finally { await app.close(); }
await writeFile(path.join(output, 'desktop.json'), JSON.stringify(report, null, 2));
