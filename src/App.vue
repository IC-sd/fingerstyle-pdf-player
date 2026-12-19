<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, toRaw, watch } from 'vue';
import { AlphaTabApi, PlayerOutputMode, synth } from '@coderline/alphatab';
import { version as appVersion } from '../package.json';
import { Guitar, Plus, Play, Pause, Square, Repeat2, Music2, FileMusic, MousePointer2, Check, SlidersHorizontal, Save, Volume2, ChevronRight, PanelRightClose, RefreshCw, CircleHelp, Undo2, Redo2, History } from '@lucide/vue';
import PdfScore from './components/PdfScore.vue';
import RhythmReview from './components/RhythmReview.vue';
import type { LayoutEdit, LibraryItem, MarkTool, Measure, OpenResult, ScoreDocument } from './types';
import { buildScore, effectiveCapo, formatTime, measurePlayable, normalizeRange, noteName, playbackTimeline } from './music';
import { GUITAR_CHANNELS, replaceGuitarMidi } from './guitar-audio';
import { editLayout } from './geometry';
import { formatBeats, parseVoices } from './notation';
import { playbackOrder } from './sequence';
import { recordRevision, redoTarget, restoreRevision, undoTarget } from './history';
import { prepareAudition } from './audition';
import { mergeRecognitionResult } from './recognition-job';

const library = ref<LibraryItem[]>([]);
const document = ref<ScoreDocument | null>(null);
const libraryOpen = ref(true);
const practicePanelOpen = ref(false);
const correctionToolsOpen = ref(false);
const pdf = shallowRef<Uint8Array>();
const selected = ref<[number, number] | null>(null);
const rangeStart = ref(1), rangeEnd = ref(1);
const inspector = ref(-1);
const pdfScore = ref<InstanceType<typeof PdfScore>>();
const measureEditor = ref<HTMLElement>();
const loading = ref(false);
const recognitionProgress = ref('');
const recognitionMode = ref<'optical' | 'neural'>('optical');
const message = ref('');
const dirty = ref(false);
const saving = ref(false);
const tab = ref<'pdf' | 'digital'>('pdf');
const scoreElement = ref<HTMLDivElement>();
const ready = ref(false);
const playing = ref(false);
const speed = ref(100);
const speedInput = ref(100), bpmInput = ref(100);
const tempoMode = ref<'score' | 'fixed'>('score');
const fixedBpm = ref(100);
const looping = ref(false);
const metronome = ref(false);
const countIn = ref(false);
const countingIn = ref(false);
const follow = ref(true);
const volume = ref(70);
const time = ref(0);
const endTime = ref(0);
const activeMeasure = ref(-1);
const activeBeat = ref(-1);
const activeBeats = ref<{ voice: number; beat: number }[]>([]);
const showSettings = ref(false);
const showHelp = ref(false);
const showHistory = ref(false);
const showAudition = ref(false);
const loadingDialog = ref<HTMLElement>();
const modalOpen = computed(() => loading.value || showSettings.value || showHelp.value || showHistory.value || showAudition.value);
let loadingFocus: HTMLElement | undefined;
let recognitionEpoch = 0;
let auditionAccepted = false;
let recordedDocument: ScoreDocument | undefined;
const editorText = ref('');
const editorError = ref('');
const editorMeter = ref<[number, number]>([4, 4]);
const editorTempo = ref(0);
const editorCapo = ref(-1);
const editorRepeatStart = ref(false);
const editorRepeatEnd = ref(0);
const editorEndings = ref('');
const editorPickup = ref(false);
const editorJump = ref(0);
const editorJumpTimes = ref(1);
const editorSegno = ref(false), editorCoda = ref(false), editorFine = ref(false), editorToCoda = ref(false);
const editorNavigation = ref<'' | 'ds' | 'dc'>('');
const editorNavigationEnding = ref<'fine' | 'coda' | 'end'>('end');
const followRepeats = ref(false);
const fingerstyle = ref(true);
let playbackPositions: ReturnType<typeof playbackTimeline> = [];
let showPlaybackPosition = false;
const markTool = ref<MarkTool>('select');
const canUndo = computed(() => Boolean(document.value) && undoTarget(document.value!) !== undefined);
const canRedo = computed(() => Boolean(document.value) && redoTarget(document.value!) !== undefined);
const markTools: { value: MarkTool; label: string }[] = [
  { value: 'select', label: '选段' }, { value: 'add', label: '框建小节' }, { value: 'split', label: '拆分小节' }, { value: 'remove', label: '删除小节' },
];
const markHint = computed(() => ({ select: '拖动框选 · Shift 点击扩展', add: '框住一个完整小节（含六条弦线与下方节奏）', split: '点击遗漏的小节线；拆分后需重新填写该小节音符', remove: '点击错误的小节区域删除；可撤销' })[markTool.value]);
let api: AlphaTabApi | undefined;
let countInStarted = false;
let lastScoreKey = '';
let renderedScoreKey = '';
let renderNumber = 0;
let renderInFlight = false;
let renderMidiReady = false;
let renderLayoutReady = false;
let renderPlayerReady = false;
let pendingStart: { key: string; countIn: boolean } | undefined;
let renderEndTime = 0;
let midiCurrent = false;
let pendingScore: { score: ReturnType<typeof buildScore>; measures: Measure[]; key: string } | undefined;
let revision = 0;
let saveTask: Promise<void> | undefined;
let resumeAfterLoad: { tick: number; playing: boolean } | undefined;
let detachProgress: (() => void) | undefined;
let lastPositionPaint = 0;
let activePositionKey = '';
const bridge = window.guitar;
function errorMessage(error: unknown): string {
  return String((error as Error).message || error).replace(/^Error invoking remote method '[^']+': (?:Error: )?/, '');
}

const selectionMeasures = computed(() => document.value && selected.value ? document.value.measures.slice(selected.value[0], selected.value[1] + 1) : []);
const capoChanges = computed(() => selectionMeasures.value.filter((m, index) => index > 0 && m.capo !== undefined
  && m.capo !== effectiveCapo(document.value!, selectionMeasures.value[index - 1])));
const practiceReady = computed(() => Boolean(document.value?.settingsConfirmed) && selectionMeasures.value.length > 0 && selectionMeasures.value.every(measurePlayable));
const audition = computed(() => document.value ? prepareAudition(document.value, selectionMeasures.value) : undefined);
const draftPlayback = computed(() => !practiceReady.value && Boolean(audition.value?.document));
const playable = computed(() => practiceReady.value || draftPlayback.value);
const readyCount = computed(() => document.value?.measures.filter(measurePlayable).length || 0);
const selectionLabel = computed(() => selected.value ? `${selected.value[0] + 1}–${selected.value[1] + 1}` : '未选择');
const currentMeasure = computed(() => document.value?.measures[inspector.value]);
const currentCapo = computed(() => {
  const score = document.value;
  if (!score) return 0;
  const measure = score.measures[activeMeasure.value] ?? selectionMeasures.value[0];
  return measure ? effectiveCapo(score, measure) : score.capo;
});
const timingDraft = computed(() => {
  const bar = currentMeasure.value;
  if (!bar || !audition.value?.estimated.includes(bar.number)) return;
  return audition.value.measures.find(m => m.id === bar.id);
});
const evidenceLabels = { explicit: '原谱标记', inferred: '推测待核对', missing: '信息不足', manual: '人工校正' };
const settingsLabels = { bpm: '速度', capo: '变调夹', tuning: '调弦', meter: '拍号' };
const baseTempo = computed(() => {
  if (!document.value) return 100;
  const index = activeMeasure.value >= 0 ? activeMeasure.value : selected.value?.[0] ?? 0;
  return document.value.measures.slice(0, index + 1).filter(m => m.tempo).at(-1)?.tempo || document.value.bpm;
});
const bpm = computed(() => tempoMode.value === 'fixed' ? fixedBpm.value : Math.round(baseTempo.value * speed.value / 100));
const playbackRate = computed(() => tempoMode.value === 'fixed' ? fixedBpm.value / (document.value?.bpm || 100) : speed.value / 100);
const selectionProblem = computed(() => {
  if (!document.value) return '';
  if (draftPlayback.value) return audition.value?.estimated.length ? `这段有 ${audition.value.estimated.length} 个小节的节奏待核对，播放前会提示估计范围。` : '这段使用原谱识别出的时值；音符尚未人工核对，请对照原谱练习。';
  if (!document.value.settingsConfirmed) return '请先确认调弦与拍号，再开始播放。';
  const pending = selectionMeasures.value.filter(m => !measurePlayable(m));
  return pending.length ? audition.value?.error || `选区中有 ${pending.length} 个小节待校正，请调整范围或校正后播放。` : '';
});

async function refreshLibrary() {
  if (bridge) library.value = await bridge.list();
}

async function save() {
  if (saveTask) return saveTask;
  if (!bridge || !document.value) return;
  saveTask = (async () => { while (dirty.value) await persist(); })();
  try { await saveTask; } finally { saveTask = undefined; }
}

async function persist() {
  if (!bridge || !document.value) return;
  saving.value = true;
  const currentId = document.value.id;
  const currentRevision = revision;
  try {
    const saved = await bridge.save(JSON.parse(JSON.stringify(toRaw(document.value))));
    if (document.value.id === currentId) {
      document.value.storageRevision = saved.storageRevision;
      if (recordedDocument?.id === currentId) recordedDocument.storageRevision = saved.storageRevision;
    }
    if (document.value.id === currentId && revision === currentRevision) dirty.value = false;
    await refreshLibrary();
  } catch (e) { message.value = `保存失败：${errorMessage(e)}`; throw e; }
  finally { saving.value = false; }
}

function stop() {
  pendingStart = undefined;
  countingIn.value = false;
  countInStarted = false;
  resumeAfterLoad = undefined;
  showPlaybackPosition = false;
  api?.stop();
  playing.value = false;
  time.value = 0;
  activeMeasure.value = -1;
  activeBeat.value = -1;
  activeBeats.value = [];
  activePositionKey = '';
  lastPositionPaint = 0;
}

async function load(result: OpenResult) {
  stop();
  ready.value = false;
  message.value = '';
  document.value = result.document;
  libraryOpen.value = false;
  practicePanelOpen.value = false;
  correctionToolsOpen.value = false;
  recordedDocument = JSON.parse(JSON.stringify(result.document));
  pdf.value = new Uint8Array(result.pdf);
  selected.value = result.document.measures.length ? [0, result.document.measures.length - 1] : null;
  inspector.value = selected.value?.[0] ?? (result.document.measures.length ? 0 : -1);
  speed.value = 100;
  tempoMode.value = 'score';
  fixedBpm.value = result.document.bpm;
  dirty.value = false;
  auditionAccepted = false;
  showAudition.value = false;
  revision++;
  tab.value = 'pdf';
  markTool.value = 'select';
  showSettings.value = false;
  await refreshLibrary();
  await nextTick();
  initPlayer();
  rebuild();
}

async function open(id: string) {
  if (!bridge || loading.value || document.value?.id === id) return;
  const job = ++recognitionEpoch;
  loading.value = true;
  try {
    if (dirty.value) await save();
    const result = await bridge.open(id);
    if (job !== recognitionEpoch) return;
    await load(result);
  } catch (e) { message.value = errorMessage(e); }
  finally {
    loading.value = false;
    recognitionProgress.value = '';
    if (job === recognitionEpoch && document.value) showSettings.value = !document.value.settingsConfirmed && document.value.measures.length > 0;
  }
}

async function importPdf() {
  if (!bridge) { message.value = '请在桌面应用中导入 PDF：运行 npm run dev 或 npm start。'; return; }
  if (loading.value) return;
  const job = ++recognitionEpoch;
  loading.value = true;
  try {
    if (dirty.value) await save();
    const result = await bridge.importPdf();
    if (result && job === recognitionEpoch) await load(result);
  } catch (e) { message.value = errorMessage(e); }
  finally {
    loading.value = false;
    recognitionProgress.value = '';
    if (job === recognitionEpoch && document.value) showSettings.value = !document.value.settingsConfirmed && document.value.measures.length > 0;
  }
}

function select(start: number, end: number) {
  if (loading.value) return;
  if (!document.value?.measures.length) { selected.value = null; return; }
  stop();
  auditionAccepted = false;
  showAudition.value = false;
  const max = document.value.measures.length - 1;
  selected.value = normalizeRange(Math.max(0, Math.min(max, start)), Math.max(0, Math.min(max, end)));
  inspector.value = selected.value[0];
  rebuild();
}

async function inspectRhythm(number: number) {
  const index = document.value?.measures.findIndex(m => m.number === number) ?? -1;
  if (index < 0) return;
  stop();
  showAudition.value = false;
  practicePanelOpen.value = true;
  tab.value = 'pdf';
  inspector.value = index;
  await nextTick();
  pdfScore.value?.focusMeasure(index);
  measureEditor.value?.scrollIntoView({ block: 'start' });
}

function changeRange(boundary: 'start' | 'end', event: Event) {
  if (!document.value?.measures.length) return;
  const value = Math.max(0, Math.min(document.value.measures.length - 1, Number((event.target as HTMLInputElement).value) - 1));
  const [start, end] = selected.value || [value, value];
  // Keep the endpoint the user just entered. Move the other endpoint with it
  // when they cross, instead of swapping it back to the old endpoint.
  if (boundary === 'start') select(value, Math.max(value, end));
  else select(Math.min(start, value), value);
}

async function recognizeAgain() {
  if (!bridge || !document.value || loading.value) return;
  const measures = selected.value ? selectionMeasures.value : currentMeasure.value ? [currentMeasure.value] : [];
  if (!measures.length) { message.value = '先选中需要识别的小节'; return; }
  const job = ++recognitionEpoch;
  const request = { documentId: document.value.id, editRevision: revision, measureIds: measures.map(m => m.id) };
  loading.value = true;
  recognitionProgress.value = recognitionMode.value === 'neural' ? '正在加载本地模型…' : '正在读取弦线、品位与节奏…';
  stop();
  try {
    const result = await bridge.rerecognize(JSON.parse(JSON.stringify(toRaw(document.value))), request.measureIds, recognitionMode.value);
    if (job !== recognitionEpoch || !document.value) return;
    document.value = mergeRecognitionResult(document.value, revision, result, request);
    populateEditor(currentMeasure.value);
    edited('重新识别选区');
    message.value = '识谱草稿已更新，已确认的小节保留。请对照原谱核对后确认。';
  } catch (e) { message.value = errorMessage(e); }
  finally { loading.value = false; recognitionProgress.value = ''; }
}

async function cancelRecognition() {
  recognitionEpoch++;
  recognitionProgress.value = '正在取消识谱…';
  try { await bridge?.cancel(); } catch (e) { message.value = errorMessage(e); }
}

function changeTool(tool: MarkTool) { if (loading.value) return; stop(); markTool.value = tool; }

function changeLayout(edit: LayoutEdit) {
  if (!document.value || loading.value) return;
  try {
    const result = editLayout(document.value, edit);
    document.value = result.document;
    inspector.value = result.focus;
    selected.value = result.focus < 0 ? null : [result.focus, result.focus];
    message.value = '';
    populateEditor(currentMeasure.value);
    edited({ add: '框建小节', split: '拆分小节', merge: '合并小节', remove: '删除小节' }[edit.type]);
  } catch (e) { message.value = errorMessage(e); }
}

function undoLayout() {
  if (!document.value || loading.value) return;
  const target = undoTarget(document.value);
  if (target !== undefined) restoreEdit(target);
}
function redoEdit() {
  if (!document.value || loading.value) return;
  const target = redoTarget(document.value);
  if (target !== undefined) restoreEdit(target);
}
function restoreEdit(target: string | null) {
  if (!document.value || loading.value) return;
  try {
    document.value = restoreRevision(document.value, target);
    recordedDocument = JSON.parse(JSON.stringify(document.value));
    const max = document.value.measures.length - 1;
    inspector.value = Math.min(inspector.value, max);
    selected.value = selected.value && max >= 0 ? normalizeRange(Math.min(selected.value[0], max), Math.min(selected.value[1], max)) : null;
    populateEditor(currentMeasure.value);
    edited();
  } catch (e) { message.value = errorMessage(e); }
}

function rebuild(keepPosition = false) {
  if (!api) return;
  const resume = keepPosition ? resumeAfterLoad ?? { tick: api.tickPosition, playing: playing.value } : undefined;
  stop();
  resumeAfterLoad = resume;
  ready.value = false;
  endTime.value = 0;
  midiCurrent = false;
  pendingScore = undefined;
  if (!document.value || !playable.value) { lastScoreKey = ''; return; }
  try {
    const source = draftPlayback.value ? audition.value!.document! : document.value;
    const selectedMeasures = draftPlayback.value ? audition.value!.measures : selectionMeasures.value;
    const measures = playbackOrder(source, selectedMeasures, followRepeats.value);
    const score = buildScore(source, measures, { fixedBpm: tempoMode.value === 'fixed' ? source.bpm : undefined });
    if (message.value.startsWith('无法准备播放：')) message.value = '';
    lastScoreKey = String(++renderNumber);
    pendingScore = { score, measures, key: lastScoreKey };
    renderPendingScore();
  } catch (e) { lastScoreKey = ''; message.value = `无法准备播放：${errorMessage(e)}`; }
}

function renderPendingScore() {
  if (!api || renderInFlight || !pendingScore) return;
  const next = pendingScore;
  pendingScore = undefined;
  renderInFlight = true;
  renderMidiReady = false;
  renderLayoutReady = false;
  renderPlayerReady = false;
  midiCurrent = false;
  renderedScoreKey = next.key;
  playbackPositions = playbackTimeline(next.score, document.value!, next.measures);
  api.renderScore(next.score);
  api.playbackSpeed = playbackRate.value;
  api.isLooping = looping.value;
  api.masterVolume = volume.value / 100;
  api.metronomeVolume = metronome.value ? 0.8 : 0;
  api.countInVolume = countIn.value ? 1 : 0;
}

function finishScoreLoad() {
  // MIDI and notation use separate workers. Loading another score before the
  // old notation bounds arrive makes those bounds refer to the new score.
  if (!renderInFlight || !renderMidiReady || !renderLayoutReady || !renderPlayerReady) return;
  renderInFlight = false;
  if (pendingScore) { renderPendingScore(); return; }
  if (!lastScoreKey || renderedScoreKey !== lastScoreKey) return;
  midiCurrent = true;
  endTime.value = renderEndTime;
  updateReady();
}

function updateReady() {
  ready.value = playable.value && midiCurrent && !renderInFlight && !pendingScore
    && renderedScoreKey === lastScoreKey && Boolean(api?.isReadyForPlayback);
  restorePlayback();
}

function togglePlay() {
  if (!api || !playable.value || !ready.value) return;
  if (!playing.value && draftPlayback.value && audition.value?.estimated.length && !auditionAccepted) { showSettings.value = false; showAudition.value = true; return; }
  markTool.value = 'select';
  showPlaybackPosition = true;
  if (playing.value) api.pause(); else startPlayback();
}

function acceptAudition() { auditionAccepted = true; showAudition.value = false; togglePlay(); }

function startPlayback() {
  const intent = { key: lastScoreKey, countIn: countIn.value };
  pendingStart = intent;
  // alphaTab applies default track gain after its playerReady callbacks.
  // Start after that callback so resume-after-reload keeps the calibration.
  queueMicrotask(() => {
    if (!api || !ready.value || pendingStart !== intent || intent.key !== renderedScoreKey) return;
    for (const channel of GUITAR_CHANNELS.flat()) api.player?.setChannelVolume(channel, 3);
    api.player?.setChannelVolume(9, 2);
    if (!api.play()) { pendingStart = undefined; countingIn.value = false; countInStarted = false; }
  });
}

function changeSpeed(value: number) {
  const switched = tempoMode.value !== 'score';
  tempoMode.value = 'score';
  speed.value = Math.min(200, Math.max(25, Number.isFinite(value) ? value : 100));
  if (switched) rebuild(true);
  else if (api) api.playbackSpeed = playbackRate.value;
}

function changeBpm(event: Event) {
  const value = Number((event.target as HTMLInputElement).value);
  if (value > 0 && document.value) {
    const switched = tempoMode.value !== 'fixed';
    fixedBpm.value = Math.round(Math.min(600, Math.max(5, value)));
    tempoMode.value = 'fixed';
    if (switched) rebuild(true);
    else if (api) api.playbackSpeed = playbackRate.value;
  }
}

function changeTempoMode(event: Event) {
  const mode = (event.target as HTMLSelectElement).value as 'score' | 'fixed';
  if (mode === tempoMode.value) return;
  if (mode === 'fixed') fixedBpm.value = bpm.value;
  tempoMode.value = mode;
  rebuild(true);
}

function edited(label: string | Event = '校正音符与设置') {
  auditionAccepted = false;
  if (document.value && recordedDocument) {
    document.value = recordRevision(recordedDocument, document.value, typeof label === 'string' ? label : '乐谱设置');
    recordedDocument = JSON.parse(JSON.stringify(document.value));
  }
  dirty.value = true; revision++; stop(); rebuild();
}

function settingsChange(field: 'bpm' | 'capo' | 'tuning') {
  if (!document.value || loading.value) return;
  document.value.bpm = Math.max(20, Math.min(300, document.value.bpm || 100));
  document.value.capo = Math.round(Math.max(0, Math.min(12, document.value.capo || 0)));
  document.value.tuning = document.value.tuning.map(v => Math.round(Math.max(28, Math.min(88, Number(v) || 40))));
  document.value.settingsEvidence = { ...document.value.settingsEvidence, [field]: { state: 'manual', detail: '手动修改，请确认设置' } };
  document.value.settingsConfirmed = false;
  edited();
}

function confirmSettings() {
  if (!document.value || loading.value) return;
  document.value.settingsConfirmed = true;
  for (const basis of Object.values(document.value.settingsEvidence || {})) if (basis) basis.checked = true;
  document.value.settingsIssues = [];
  edited();
  if (!selected.value && document.value.measures.length) selected.value = [0, document.value.measures.length - 1];
  rebuild();
}

function populateEditor(measure?: Measure) {
  editorError.value = '';
  editorMeter.value = measure ? [...measure.meter] : [4, 4];
  editorText.value = measure ? formatBeats(measure) : '';
  editorTempo.value = measure?.tempo || 0;
  editorCapo.value = measure?.capo ?? -1;
  editorRepeatStart.value = Boolean(measure?.repeatStart);
  editorRepeatEnd.value = measure?.repeatEnd || 0;
  editorEndings.value = measure?.endings?.join(',') || '';
  editorPickup.value = Boolean(measure?.pickup || measure?.shortEnding);
  const jump = document.value?.jumps?.find(j => j.fromId === measure?.id);
  editorJump.value = jump ? (document.value!.measures.findIndex(m => m.id === jump.toId) + 1) : 0;
  editorJumpTimes.value = jump?.times || 1;
  editorSegno.value = Boolean(measure?.segno); editorCoda.value = Boolean(measure?.coda);
  editorFine.value = Boolean(measure?.fine); editorToCoda.value = Boolean(measure?.toCoda);
  editorNavigation.value = measure?.navigation?.kind || '';
  editorNavigationEnding.value = measure?.navigation?.ending || 'end';
}

function applyEditor() {
  if (loading.value) return;
  const measure = currentMeasure.value;
  if (!measure) return;
  try {
    const [beats, ...voices] = parseVoices(editorText.value, measure);
    const totals = [beats, ...voices].map(v => v.reduce((s, b) => s + b.duration, 0)).join(' / ');
    if (!Number.isInteger(editorMeter.value[0]) || editorMeter.value[0] < 1 || editorMeter.value[0] > 12) throw new Error('拍号分子应为 1–12 的整数');
    for (const voice of [beats, ...voices]) for (const beat of voice) beat.rhythmEvidence = { state: 'manual', detail: '手动填写并确认时值', checked: true };
    const updated: Measure = { ...measure, meter: [...editorMeter.value], beats, voices, confirmed: true, pickup: editorPickup.value && !measure.shortEnding, shortEnding: editorPickup.value && measure.shortEnding, unresolved: [] };
    if (!measurePlayable(updated)) throw new Error(`各声部时值合计 ${totals} 拍，请分别按 ${editorMeter.value[0]}/${editorMeter.value[1]} 补齐，且同弦不能同时出现两个音。`);
    measure.beats = beats;
    measure.voices = voices.length ? voices : undefined;
    measure.source = 'manual';
    measure.meter = updated.meter;
    measure.pickup = updated.pickup;
    measure.shortEnding = updated.shortEnding;
    measure.confirmed = true;
    measure.issues = [];
    measure.unresolved = [];
    measure.scaleCheck = undefined;
    measure.evidence = { pitch: { state: 'manual', detail: '手动填写并确认音符', checked: true }, rhythm: { state: 'manual', detail: '手动填写并确认时值', checked: true } };
    edited('校正小节音符');
    editorError.value = '';
  } catch (e) { editorError.value = errorMessage(e); }
}

function keyboard(event: KeyboardEvent) {
  if (modalOpen.value) {
    if (event.key === 'Tab') {
      const dialogs = [...window.document.querySelectorAll<HTMLElement>('[role="dialog"]')].filter(node => node.getClientRects().length);
      const dialog = dialogs.at(-1);
      const controls = [...(dialog?.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]') || [])].filter(node => node.getClientRects().length);
      if (controls.length) {
        event.preventDefault();
        const current = controls.indexOf(window.document.activeElement as HTMLElement);
        const index = current < 0 ? (event.shiftKey ? controls.length - 1 : 0) : (current + (event.shiftKey ? controls.length - 1 : 1)) % controls.length;
        controls[index]?.focus();
      }
    }
    return;
  }
  if ((event.ctrlKey || event.metaKey) && event.code === 'KeyZ' && !['INPUT', 'TEXTAREA'].includes((event.target as HTMLElement).tagName)) {
    event.preventDefault(); if (event.shiftKey) redoEdit(); else undoLayout(); return;
  }
  if (['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes((event.target as HTMLElement).tagName) || event.ctrlKey || event.metaKey) return;
  if (event.code === 'Space') { event.preventDefault(); togglePlay(); }
  if (event.code === 'Escape') { stop(); markTool.value = 'select'; }
}

watch(inspector, () => populateEditor(currentMeasure.value));
watch(selected, range => {
  rangeStart.value = range ? range[0] + 1 : 1;
  rangeEnd.value = range ? range[1] + 1 : 1;
});
watch(bpm, value => { bpmInput.value = value; });
watch(speed, value => { speedInput.value = Math.round(value); });
watch(document, () => populateEditor(currentMeasure.value));
watch(looping, value => { if (api) api.isLooping = value; });
watch(metronome, value => { if (api) api.metronomeVolume = value ? 0.8 : 0; });
watch(countIn, value => { if (api) api.countInVolume = value ? 1 : 0; });
watch(volume, value => { if (api) api.masterVolume = value / 100; });
watch(loading, async busy => {
  if (busy) {
    loadingFocus = window.document.activeElement instanceof HTMLElement ? window.document.activeElement : undefined;
    await nextTick();
    loadingDialog.value?.querySelector<HTMLButtonElement>('button')?.focus();
  } else {
    await nextTick();
    const modal = [...window.document.querySelectorAll<HTMLElement>('.modal-backdrop .modal')].at(-1);
    if (modal) modal.querySelector<HTMLElement>('button, input, textarea, select')?.focus();
    else if (loadingFocus?.isConnected) loadingFocus.focus({ preventScroll: true });
    loadingFocus = undefined;
  }
});
watch(followRepeats, () => rebuild());
watch(fingerstyle, () => rebuild(true));

function restorePlayback() {
  if (!api || !ready.value || !resumeAfterLoad) return;
  const resume = resumeAfterLoad;
  resumeAfterLoad = undefined;
  showPlaybackPosition = resume.playing || resume.tick > 0;
  api.tickPosition = resume.tick;
  if (resume.playing) startPlayback();
}

function initPlayer() {
  if (api) return;
  if (scoreElement.value) {
    // Keep audio rendering off the PDF/UI thread. The desktop PCM stress
    // check covers buffer starvation as well as successful playback startup.
    api = new AlphaTabApi(scoreElement.value, {
      core: { fontDirectory: './font/' },
      display: { scale: 0.95, staveProfile: 'Tab' },
      player: { enablePlayer: true, outputMode: PlayerOutputMode.WebAudioAudioWorklets, bufferTimeInMilliseconds: 2000, soundFont: './soundfont/meta-steel-guitar.sf2', enableCursor: true, enableUserInteraction: false, scrollMode: 'Off' },
    });
    api.error.on(error => { message.value = `播放器：${error.message}`; ready.value = false; renderInFlight = false; });
    api.midiLoad.on(file => {
      if (api?.score) replaceGuitarMidi(file, api.score, api.settings, fingerstyle.value);
    });
    api.midiLoaded.on(event => {
      renderMidiReady = true;
      renderEndTime = event.endTime;
      finishScoreLoad();
    });
    api.postRenderFinished.on(() => { renderLayoutReady = true; finishScoreLoad(); });
    api.playerReady.on(() => {
      // The worker wrapper can report its previous ready state immediately
      // before midiLoaded. Only a subsequent ready event belongs to this MIDI.
      if (renderInFlight && renderMidiReady) { renderPlayerReady = true; finishScoreLoad(); }
      else updateReady();
    });
    // Use alphaTab's hit testing, while keeping the PDF selection as the
    // single practice range. Its built-in drag range would create a second,
    // invisible playback range unrelated to the PDF controls.
    api.beatMouseDown.on(beat => {
      if (!ready.value || countingIn.value || tab.value !== 'digital' || renderedScoreKey !== lastScoreKey || beat.voice.bar.staff.track.index !== 0) return;
      showPlaybackPosition = true;
      const tick = beat.absolutePlaybackStart;
      const position = playbackPositions.find(p => p.start === tick && p.voice === beat.voice.index && p.renderedBeat === beat.index);
      if (position) inspector.value = position.measure;
      api!.tickPosition = tick;
    });
    api.playerStateChanged.on(event => {
      playing.value = event.state === synth.PlayerState.Playing;
      if (playing.value && pendingStart?.key === renderedScoreKey) {
        countingIn.value = pendingStart.countIn;
        countInStarted = countingIn.value;
        pendingStart = undefined;
      }
      // A stop acknowledgement from the preceding score must not clear a
      // newer start request while the worker is loading the replacement MIDI.
      if (!playing.value && !pendingStart) { countingIn.value = false; countInStarted = false; }
    });
    api.playerPositionChanged.on(event => {
      if (!midiCurrent || renderedScoreKey !== lastScoreKey) return;
      // alphaTab emits song positions only for the main score, not count-in.
      // A queued seek can arrive before play is acknowledged when restoring
      // a score. Only the subsequent main-score position ends the count-in.
      if (countingIn.value && event.isSeek) return;
      if (countInStarted && !event.isSeek) { countingIn.value = false; countInStarted = false; }
      // The audio clock can report far more often than the screen can paint.
      // Keep PDF updates away from the audio output's scheduling deadline.
      const now = performance.now();
      if (!event.isSeek && now - lastPositionPaint < 33) return;
      lastPositionPaint = now;
      time.value = event.currentTime;
      endTime.value = event.endTime;
      if (!showPlaybackPosition) return;
      // PDF cursor follows the audio scheduler's tick clock. Renderer beat
      // events depend on SVG visibility and can include earlier ringing notes.
      const positions = playbackPositions.filter(p => event.currentTick >= p.start && event.currentTick < p.end);
      const position = positions.find(p => p.hasNotes) || positions[0];
      const key = positions.map(p => `${p.measure}:${p.voice}:${p.beat}`).join('|');
      if (key !== activePositionKey) {
        activePositionKey = key;
        activeBeats.value = positions.map(p => ({ voice: p.voice, beat: p.beat }));
        activeMeasure.value = position?.measure ?? -1;
        activeBeat.value = position?.beat ?? -1;
      }
    });
  }
}

function applyStructure() {
  const measure = currentMeasure.value;
  if (!measure || !document.value || loading.value) return;
  try {
    if (!Number.isInteger(editorTempo.value) || (editorTempo.value !== 0 && (editorTempo.value < 20 || editorTempo.value > 300))) throw new Error('段落 BPM 应为 20–300，0 表示沿用前面速度');
    if (!Number.isInteger(editorCapo.value) || editorCapo.value < -1 || editorCapo.value > 12) throw new Error('段落变调夹应为 0–12，-1 表示沿用');
    if (![0, 2, 3, 4, 5, 6, 7, 8].includes(editorRepeatEnd.value)) throw new Error('反复次数应为 2–8，0 表示无反复');
    const endings = editorEndings.value.trim() ? editorEndings.value.split(',').map(Number) : [];
    if (endings.some(v => !Number.isInteger(v) || v < 1 || v > 8)) throw new Error('结尾编号用逗号分隔，范围 1–8');
    if (!Number.isInteger(editorJump.value) || editorJump.value < 0 || editorJump.value > document.value.measures.length) throw new Error('跳转目标小节超出范围');
    if (!Number.isInteger(editorJumpTimes.value) || editorJumpTimes.value < 1 || editorJumpTimes.value > 8) throw new Error('跳转次数应为 1–8');
    Object.assign(measure, { tempo: editorTempo.value || undefined, capo: editorCapo.value < 0 ? undefined : editorCapo.value, repeatStart: editorRepeatStart.value, repeatEnd: editorRepeatEnd.value || undefined, endings, pickup: editorPickup.value && !measure.shortEnding, shortEnding: editorPickup.value && measure.shortEnding });
    Object.assign(measure, { segno: editorSegno.value, coda: editorCoda.value, fine: editorFine.value, toCoda: editorToCoda.value,
      navigation: editorNavigation.value ? { kind: editorNavigation.value, ending: editorNavigationEnding.value } : undefined });
    document.value.jumps = document.value.jumps?.filter(j => j.fromId !== measure.id) || [];
    if (editorJump.value) document.value.jumps.push({ id: `jump-${measure.id}`, fromId: measure.id, toId: document.value.measures[editorJump.value - 1].id, times: editorJumpTimes.value });
    edited('修改小节结构');
    editorError.value = '';
  } catch (e) { editorError.value = errorMessage(e); }
}

onMounted(async () => {
  bridge?.onClosing(async () => { recognitionEpoch++; try { await save(); await bridge.close(); } catch { } });
  detachProgress = bridge?.onProgress(progress => { recognitionProgress.value = progress.message; });
  initPlayer();
  window.addEventListener('keydown', keyboard);
  try { await refreshLibrary(); } catch (e) { message.value = errorMessage(e); }
});
onBeforeUnmount(() => { recognitionEpoch++; detachProgress?.(); window.removeEventListener('keydown', keyboard); api?.destroy(); });
</script>

<template>
  <div class="app-shell" :class="{ 'has-score': Boolean(document), 'library-open': libraryOpen, 'practice-open': practicePanelOpen }">
    <aside v-show="!document || libraryOpen" class="sidebar" :inert="modalOpen">
      <div class="brand"><div class="brand-icon"><Guitar :size="24" /></div><div><strong>弦间</strong><span>FINGERSTYLE STUDIO</span></div></div>
      <button class="import-button" :disabled="loading" @click="importPdf"><Plus :size="18" />{{ loading ? '正在读取乐谱…' : '导入 PDF 乐谱' }}</button>
      <div class="sidebar-heading"><span>我的乐谱</span><span class="count">{{ library.length }}</span></div>
      <nav class="library-list" aria-label="我的乐谱">
        <button v-for="item in library" :key="item.id" class="library-item" :class="{ active: document?.id === item.id }" :disabled="loading" @click="open(item.id)">
          <FileMusic :size="19" /><div><strong>{{ item.name }}</strong><small>{{ item.pages }} 页 · {{ item.ready ? `${item.ready}/${item.total} 小节可练习` : `识谱草稿 · ${item.total} 小节` }}</small></div>
        </button>
        <p v-if="!library.length" class="library-empty">把喜欢的谱子放在这里，<br />从一小段开始练习。</p>
      </nav>
      <div class="sidebar-foot"><span class="status-dot" />本地乐谱，离线练习<button aria-label="使用说明" @click="showHelp = true"><CircleHelp :size="18" /></button></div>
    </aside>

    <main class="workspace" :inert="modalOpen">
      <header class="topbar"><div class="breadcrumbs">我的乐谱<ChevronRight :size="14" /><span>指弹练习</span></div><span class="version">{{ appVersion }}</span></header>
      <div v-if="message" class="notice app-message" :class="{ error: !message.startsWith('已取消') }" role="alert">{{ message }}<button @click="message = ''">关闭</button></div>
      <section v-if="!document" class="welcome">
        <div class="welcome-icon"><Guitar :size="54" :stroke-width="1.3" /></div>
        <span class="eyebrow">一段，一遍，慢慢来。</span>
        <h1>让陌生的谱子，<br />变成听得见的旋律。</h1>
        <p>导入你的指弹 PDF，选一段、慢一点，<br />跟着木吉他的声音找到节奏。</p>
        <button class="primary-button" :disabled="loading" @click="importPdf"><Plus :size="18" />{{ loading ? '正在读取…' : '导入第一份乐谱' }}</button>
        <div class="welcome-features"><span><Play :size="16" />听谱跟弹</span><span><Repeat2 :size="16" />选段循环</span><span><SlidersHorizontal :size="16" />自由变速</span></div>
        <div class="scope-note">支持矢量与图片六线谱识别；图片结果核对确认后可练习。</div>
      </section>
      <template v-else>
        <section class="score-header">
          <button class="quiet-button library-toggle" :class="{ toggled: libraryOpen }" :aria-pressed="libraryOpen" :title="libraryOpen ? '隐藏乐谱库' : '显示乐谱库'" @click="libraryOpen = !libraryOpen"><FileMusic :size="16" />乐谱库</button>
          <div class="score-heading"><h1 :title="document.name">{{ document.name }}</h1><div class="score-meta"><span>{{ document.pages.length }} 页</span><span>{{ document.bpm }} BPM {{ document.settingsEvidence?.bpm?.state === 'missing' ? '建议值' : document.settingsEvidence?.bpm?.state === 'inferred' && !document.settingsEvidence?.bpm?.checked ? '识别值' : '原速' }}</span><span>变调夹 {{ currentCapo }} 品{{ capoChanges.length ? ' · 随段落切换' : '' }}</span><span class="ready-badge">{{ readyCount ? `${readyCount} 小节通过校验` : '识谱草稿' }} · 共 {{ document.measures.length }} 小节</span></div></div>
          <div class="header-actions"><span v-if="dirty" class="unsaved">有未保存校正</span><button class="quiet-button" :disabled="!dirty || saving" @click="save().catch(() => {})"><Save :size="16" />{{ saving ? '保存中' : '保存校正' }}</button><button class="icon-button" aria-label="调弦与乐谱设置" @click="showSettings = !showSettings"><SlidersHorizontal :size="18" /></button></div>
        </section>
        <div class="view-toolbar"><div class="view-tabs"><button :class="{ active: tab === 'pdf' }" @click="tab = 'pdf'">原谱</button><button :class="{ active: tab === 'digital' }" @click="tab = 'digital'">练习段数字谱</button></div><div class="viewer-tools"><span>{{ markHint }}</span><label><input v-model="follow" type="checkbox" />跟随播放</label><button class="quiet-button" :class="{ toggled: correctionToolsOpen }" :aria-pressed="correctionToolsOpen" @click="correctionToolsOpen = !correctionToolsOpen">校正工具</button><button class="quiet-button" :class="{ toggled: practicePanelOpen }" :aria-pressed="practicePanelOpen" :title="practicePanelOpen ? '隐藏练习设置' : '显示练习设置'" @click="practicePanelOpen = !practicePanelOpen"><SlidersHorizontal :size="14" />练习设置</button></div></div>
        <div v-show="correctionToolsOpen" class="mark-toolbar" aria-label="校正工具"><template v-if="tab === 'pdf'"><button v-for="tool in markTools" :key="tool.value" class="quiet-button" :class="{ toggled: markTool === tool.value }" :aria-pressed="markTool === tool.value" @click="changeTool(tool.value)">{{ tool.label }}</button></template><button class="quiet-button" aria-label="撤销修改" :disabled="!canUndo || loading" @click="undoLayout"><Undo2 :size="14" />撤销</button><button class="quiet-button" aria-label="重做修改" :disabled="!canRedo || loading" @click="redoEdit"><Redo2 :size="14" />重做</button><button class="quiet-button" aria-label="修订历史" @click="showHistory = true"><History :size="14" />历史</button><span>音符、设置与边界修改均可撤销</span></div>
        <div class="score-body">
          <section class="score-scroll">
            <PdfScore ref="pdfScore" v-if="pdf" v-show="tab === 'pdf'" :key="document.id" :document="document" :pdf="pdf" :selection="selected" :active-measure="activeMeasure" :active-beat="activeBeat" :active-beats="activeBeats" :follow="follow" :tool="markTool" @select="select" @inspect="inspector = $event" @layout="changeLayout" @error="message = $event" />
            <div v-show="tab === 'digital'" class="digital-wrap"><div v-if="!playable" class="notice">{{ selectionProblem || '先在原谱上选择可练习的小节。' }}</div><div v-if="playable" class="digital-caption">第 {{ selectionLabel }} 小节 · 点击音符定位，按播放键开始</div></div>
            <div ref="scoreElement" class="digital-score" :class="{ hidden: tab !== 'digital' || !playable }" />
          </section>
          <aside v-show="practicePanelOpen" class="practice-panel">
            <div class="panel-heading"><strong>练习范围</strong><MousePointer2 :size="17" /></div>
            <div class="range-card"><span>当前选中</span><strong>{{ selected ? `第 ${selectionLabel} 小节` : '尚未选择' }}</strong><small>{{ selectionMeasures.length }} 个小节 · {{ looping ? '循环练习' : '单次播放' }}</small></div>
            <div class="range-inputs"><label>起点<input aria-label="练习起点" type="number" min="1" :max="document.measures.length" :disabled="!document.measures.length" v-model.number="rangeStart" @change="changeRange('start', $event)" /></label><span>—</span><label>终点<input aria-label="练习终点" type="number" min="1" :max="document.measures.length" :disabled="!document.measures.length" v-model.number="rangeEnd" @change="changeRange('end', $event)" /></label></div>
            <button class="text-button" :disabled="!document.measures.length" @click="select(0, document.measures.length - 1)"><RefreshCw :size="14" />选择整首歌曲</button>
            <p v-if="capoChanges.length" class="section-capos">变调夹自动切换 · {{ capoChanges.map(m => `第 ${m.number} 小节换到 ${m.capo} 品`).join('，') }}</p>
            <RhythmReview v-if="audition?.document && audition.estimated.length" :numbers="audition.estimated" :reasons="audition.reasons" :current="currentMeasure?.number" @inspect="inspectRhythm" />
            <div v-else-if="selectionProblem" class="notice warning">{{ selectionProblem }}</div>
            <button v-if="draftPlayback" class="quiet-button full" :disabled="!ready" @click="togglePlay">{{ playing ? '暂停播放' : '播放识别乐谱' }}</button>
            <p class="practice-tip">原谱上的绿色区域可以练习。橙色虚线表示需要核对，点击小节可查看。</p>
            <label class="checkbox-row" title="突出旋律，减轻伴奏、闷弦和打板力度。关闭后使用原始力度。"><input v-model="fingerstyle" type="checkbox" />指弹力度</label>
            <label class="checkbox-row"><input v-model="followRepeats" type="checkbox" />按反复与跳转演奏</label><p v-if="document.navigationNotice" class="practice-tip">原谱有导航标记，请在小节设置中核对反复与跳转。关闭上方选项可直行练习。</p><div class="recognition-controls"><select v-model="recognitionMode" aria-label="识谱方式"><option value="optical">本地数字与节奏识别</option><option value="neural">本地模型识谱</option></select><button class="quiet-button full" :disabled="loading" @click="recognizeAgain"><RefreshCw :size="14" />识别选区未确认小节</button></div>
            <div v-if="currentMeasure" ref="measureEditor" class="measure-editor">
              <div class="panel-heading"><strong>第 {{ currentMeasure.number }} 小节</strong><span class="badge" :class="{ amber: !measurePlayable(currentMeasure) }">{{ measurePlayable(currentMeasure) ? '可练习' : '待校正' }}</span></div>
              <p v-for="issue in currentMeasure.issues" :key="issue" class="issue">{{ issue }}</p>
              <div v-if="currentMeasure.evidence" class="recognition-evidence" aria-label="识别依据"><p :title="currentMeasure.evidence.pitch.detail">音符 · {{ evidenceLabels[currentMeasure.evidence.pitch.state] }}</p><p :title="currentMeasure.evidence.rhythm.detail">节奏 · {{ evidenceLabels[currentMeasure.evidence.rhythm.state] }}</p><p v-if="currentMeasure.scaleCheck" aria-label="清晰度核对">清晰度核对 · {{ currentMeasure.scaleCheck.agreement ? '结果一致，仍需确认' : '存在分歧，请核对候选' }}</p><small v-for="(item, index) in currentMeasure.unresolved" :key="index">待核对：{{ item.string ? `${item.string} 弦 ` : '' }}「{{ item.raw }}」</small></div>
              <button class="text-button" @click="changeLayout({ type: 'merge', index: inspector })">合并右侧小节（合并后重新校正）</button>
              <details><summary>核对 / 修改音符</summary><p class="editor-help">每行一拍组：<code>4 4:2</code> 是四分音符、4 弦 2 品；<code>8 2:3,3:0</code> 是同时拨弦。<code>4 r</code> 是休止，末尾 H 表示击勾弦。附点如 4.，连音如 T3:2；PM 整拍闷音、DS/US 扫弦、AR 琶音、TAP 点弦、tap/slap 打板。<code>16 2:0,3:0 DS slap</code> 表示下扫弦同时打板。泛音如 1:12@N12 或 2:7@A12；~ 延音，<code>1:/8</code> 滑入 8 品，<code>1:8/</code> 滑向下一音，<code>4:5v</code> 向低品滑出，<code>2:7b</code> 上推半音后回落，<code>3:2,5:1m</code> 只闷五弦。G 为拍前装饰音，不占主拍。独立旋律和低音可分段填写 [声部 1]、[声部 2]，每个声部单独补齐拍数。</p><label class="meter-editor">拍号<input v-model.number="editorMeter[0]" type="number" min="1" max="12" aria-label="小节拍号分子" /><span>/</span><select v-model.number="editorMeter[1]" aria-label="小节拍号分母"><option :value="2">2</option><option :value="4">4</option><option :value="8">8</option><option :value="16">16</option></select></label><label class="checkbox-row"><input v-model="editorPickup" type="checkbox" />弱起或短尾小节（允许不足整小节）</label><div v-if="timingDraft" class="timing-draft">
                  <p>{{ audition?.reasons[currentMeasure.number] }}。可先填入试听时值，对照原谱修改后再确认。</p>
                  <button class="text-button" :disabled="editorText !== formatBeats(currentMeasure)" @click="editorText = formatBeats(timingDraft)">填入试听时值</button>
                  <button class="text-button" :disabled="editorText !== formatBeats(timingDraft)" @click="editorText = formatBeats(currentMeasure)">还原识别结果</button>
                </div>
                <textarea v-model="editorText" spellcheck="false" aria-label="小节音符校正" /><p v-if="editorError" class="issue">{{ editorError }}</p><button class="quiet-button full" @click="applyEditor"><Check :size="15" />应用并确认这一小节</button></details><details><summary>速度 / 反复 / 跳转</summary><div class="structure-grid"><label>段落 BPM（0 沿用）<input v-model.number="editorTempo" type="number" min="0" max="300" aria-label="段落 BPM" /></label><label>段落变调夹（-1 沿用）<input v-model.number="editorCapo" type="number" min="-1" max="12" aria-label="段落变调夹" /></label><label>结束反复次数<input v-model.number="editorRepeatEnd" type="number" min="0" max="8" aria-label="结束反复次数" /></label><label>结尾编号（如 1,2）<input v-model="editorEndings" aria-label="结尾编号" /></label><label>跳到小节（0 无）<input v-model.number="editorJump" type="number" min="0" :max="document.measures.length" aria-label="跳转目标" /></label><label>跳转次数<input v-model.number="editorJumpTimes" type="number" min="1" max="8" aria-label="跳转次数" /></label></div><label class="checkbox-row"><input v-model="editorRepeatStart" type="checkbox" />反复开始</label><div class="structure-grid"><label>返回指令<select v-model="editorNavigation" aria-label="返回指令"><option value="">无</option><option value="ds">D.S. 返回 Segno</option><option value="dc">D.C. 返回开头</option></select></label><label>返回后结束方式<select v-model="editorNavigationEnding" aria-label="返回结束方式"><option value="end">演奏到末尾</option><option value="fine">al Fine</option><option value="coda">al Coda</option></select></label></div><label class="checkbox-row"><input v-model="editorSegno" type="checkbox" />Segno 返回起点</label><label class="checkbox-row"><input v-model="editorCoda" type="checkbox" />Coda 尾声起点</label><label class="checkbox-row"><input v-model="editorFine" type="checkbox" />Fine 返回后结束</label><label class="checkbox-row"><input v-model="editorToCoda" type="checkbox" />To Coda 返回后进入尾声</label><button class="quiet-button full" @click="applyStructure">保存小节结构</button></details><details v-if="currentMeasure.scaleCheck?.alternatives.length"><summary>核对候选差异</summary><p v-for="(candidate, index) in currentMeasure.scaleCheck.alternatives" :key="index" class="candidate-summary">候选 {{ index + 1 }}：{{ candidate }}</p></details>
            </div>
            <div v-if="!document.measures.length" class="notice warning">暂未定位到小节，可使用「框建小节」在原谱上补充，再填写音符与节奏。</div>
          </aside>
        </div>
      </template>
      <footer class="transport">
        <div class="transport-controls"><button class="icon-button stop" aria-label="停止" :disabled="!document" @click="stop"><Square :size="17" /></button><button class="play-button" :disabled="!playable || !ready" :aria-label="playing ? '暂停' : '播放'" @click="togglePlay"><Pause v-if="playing" :size="22" fill="currentColor" /><Play v-else :size="22" fill="currentColor" /></button><button class="icon-button" :class="{ toggled: looping }" aria-label="循环播放" :aria-pressed="looping" @click="looping = !looping"><Repeat2 :size="20" /></button></div>
        <div class="transport-position"><div><strong>{{ playing ? (countingIn ? '预备拍…' : draftPlayback ? '正在播放 · 识谱待核对' : '正在练习') : !document ? '准备开始' : !playable ? '需要补充识谱信息' : ready ? draftPlayback ? '准备播放 · 识谱待核对' : '准备播放' : '正在准备音源' }}</strong><span>{{ document && selected ? `第 ${selectionLabel} 小节` : '导入一份乐谱' }}</span></div><div class="progress-track"><div :style="{ width: `${endTime ? time / endTime * 100 : 0}%` }" /></div><small>{{ formatTime(time) }} / {{ formatTime(endTime) }}</small></div>
        <div class="tempo-control"><label><select aria-label="速度模式" :value="tempoMode" @change="changeTempoMode"><option value="score">按原谱变速</option><option value="fixed">固定 BPM</option></select><input aria-label="播放 BPM" type="number" min="5" max="600" v-model.number="bpmInput" :disabled="!document" @change="changeBpm" /><span>BPM · ♩</span></label><div class="speed-presets"><button v-for="value in [50, 75, 100]" :key="value" :class="{ active: tempoMode === 'score' && speed === value }" @click="changeSpeed(value)">{{ value }}%</button><input aria-label="播放速度百分比" type="number" min="25" max="200" v-model.number="speedInput" :disabled="tempoMode === 'fixed'" @change="changeSpeed(Number(($event.target as HTMLInputElement).value))" /><span>%</span></div></div>
        <div class="sound-controls"><div class="sound-toggles"><button class="quiet-button" :class="{ toggled: metronome }" :aria-pressed="metronome" @click="metronome = !metronome"><Music2 :size="17" />节拍器</button><button class="quiet-button" :class="{ toggled: countIn }" :aria-pressed="countIn" aria-label="预备一小节" title="播放或恢复前先打一小节预备拍" @click="countIn = !countIn">预备拍</button></div><label><Volume2 :size="17" /><input v-model.number="volume" type="range" min="0" max="100" aria-label="音量" /></label></div>
      </footer>
    </main>

    <div v-if="showAudition && document && audition" class="modal-backdrop">
      <section class="modal" role="dialog" aria-modal="true" aria-label="节奏待核对">
        <h2>部分小节的节奏待核对</h2>
        <p>第 {{ selectionLabel }} 小节 · {{ bpm }} BPM · 变调夹 {{ currentCapo }} 品{{ capoChanges.length ? '起，随段落切换' : '' }} · {{ document.tuning.map(noteName).join(' / ') }}</p>
        <p>试听会尽量保留已读出的节奏。估计的时值只用于本次播放，原谱和校正记录保持不变。</p>
        <p v-if="!document.settingsConfirmed" class="issue">调弦、拍号与速度尚未确认，本次按当前建议设置播放。</p>
        <RhythmReview :numbers="audition.estimated" :reasons="audition.reasons" @inspect="inspectRhythm" />
        <button class="primary-button full" :disabled="!ready" @click="acceptAudition">按估计节奏播放</button>
        <button class="quiet-button full" @click="inspectRhythm(audition.estimated[0])">返回校正</button>
      </section>
    </div>
    <div v-if="loading" class="modal-backdrop"><section ref="loadingDialog" class="modal" role="dialog" aria-modal="true" aria-label="正在识谱"><h2>正在识谱</h2><p role="status">{{ recognitionProgress || '正在读取乐谱…' }}</p><p>只读取源谱；完成后可核对识别结果。</p><button class="quiet-button" @click="cancelRecognition">取消识谱</button></section></div>
    <div v-if="showSettings && document" class="modal-backdrop" @click.self="showSettings = false"><section class="modal" role="dialog" aria-modal="true" aria-label="乐谱设置"><div class="panel-heading"><h2>调弦与乐谱设置</h2><button class="icon-button" aria-label="关闭设置" @click="showSettings = false"><PanelRightClose :size="19" /></button></div><p>核对原谱上的速度、变调夹和调弦。修改后会停止当前播放。</p><p v-for="issue in document.settingsIssues" :key="issue" class="issue">{{ issue }}</p><div v-if="document.settingsEvidence" class="recognition-evidence" aria-label="乐谱设置依据"><p v-for="(basis, key) in document.settingsEvidence" :key="key" :title="[basis?.detail, basis?.raw].filter(Boolean).join('\n')">{{ settingsLabels[key] }} · {{ basis ? evidenceLabels[basis.state] : '信息不足' }}{{ basis?.checked ? '（已核对）' : '' }}<small v-if="key === 'tuning' && !basis?.checked">{{ basis?.detail }}</small></p></div><div class="settings-grid"><label>原速 BPM<input v-model.number="document.bpm" type="number" min="20" max="300" @change="settingsChange('bpm')" /></label><label>变调夹品位<input v-model.number="document.capo" type="number" min="0" max="12" @change="settingsChange('capo')" /></label></div><div class="tuning-grid"><label v-for="(_, index) in document.tuning" :key="index">{{ index + 1 }} 弦 · {{ noteName(document.tuning[index]) }}<input v-model.number="document.tuning[index]" type="number" min="28" max="88" @change="settingsChange('tuning')" /></label></div><small>调弦输入 MIDI 音高；标准调弦从 1 弦到 6 弦为 64、59、55、50、45、40。</small><label class="checkbox-row"><input v-model="document.letRing" type="checkbox" @change="edited" />让音符自然延续（let ring）</label><button class="primary-button full" @click="confirmSettings(); showSettings = false"><Check :size="17" />确认设置</button><button v-if="draftPlayback" class="quiet-button full" :disabled="!ready" @click="showSettings = false; togglePlay()">按当前设置播放</button></section></div>
    <div v-if="showHistory && document" class="modal-backdrop" @click.self="showHistory = false"><section class="modal" role="dialog" aria-modal="true" aria-label="修订历史"><h2>修订历史</h2><p>恢复某次修改，之后的版本仍保留在历史中。</p><button class="quiet-button full" :disabled="!document.history?.head" @click="restoreEdit(null)">恢复历史起点</button><div class="revision-list"><button v-for="entry in [...(document.history?.entries || [])].reverse()" :key="entry.id" class="quiet-button full" :disabled="document.history?.head === entry.id" @click="restoreEdit(entry.id)"><span>{{ entry.label }}</span><small>{{ new Date(entry.time).toLocaleString('zh-CN') }}</small><Check v-if="document.history?.head === entry.id" :size="16" /></button><p v-if="!document.history?.entries.length">还没有校正记录</p></div><button class="primary-button full" @click="showHistory = false">关闭历史</button></section></div>
    <div v-if="showHelp" class="modal-backdrop" @click.self="showHelp = false"><section class="modal" role="dialog" aria-modal="true" aria-label="使用说明"><h2>从一小段开始</h2><ol><li>导入本地 PDF，应用会保留副本，源文件只读。</li><li>在原谱上拖动框选，靠近上下边缘自动滚动，可连续跨页；Shift 点击也能扩展。</li><li>边界识别有误时，可框建、拆分、删除或合并小节；音符与设置也可撤销、重做及历史恢复。</li><li>时值完整的段落可直接播放；需要估计节奏时会提示范围。对照原谱修改弦、品位与时值，确认后保存以继续练习。</li><li>按空格播放，循环按钮重播当前练习段；百分比和 BPM 可放慢速度。</li><li>数字谱可点击音符定位；开启预备拍后，播放或恢复前先打一小节，方便跟弹进入。</li></ol><p>图片谱会生成识谱草稿，需核对确认；复杂符号可以在音符及结构设置中校正。支持泛音、闷音、连音、扫弦与打板；打板使用鼓组近似，旋律使用 MetaOpenSound 六弦钢弦吉他录音音源。</p><button class="primary-button full" @click="showHelp = false">开始练习</button></section></div>
  </div>
</template>
