<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy, type PDFDocumentLoadingTask, type RenderTask } from 'pdfjs-dist';
import worker from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import type { Beat, LayoutEdit, MarkTool, Measure, ScoreDocument } from '../types';
import { measurePlayable, measureVoices } from '../music';
import { gestureRange } from '../selection';

GlobalWorkerOptions.workerSrc = worker;
const props = defineProps<{ document: ScoreDocument; pdf: Uint8Array; selection: [number, number] | null; activeMeasure: number; activeBeat: number; activeBeats: { voice: number; beat: number }[]; follow: boolean; tool: MarkTool }>();
const emit = defineEmits<{ select: [start: number, end: number]; inspect: [index: number]; error: [message: string]; layout: [edit: LayoutEdit] }>();
const holder = ref<HTMLDivElement>();
const error = ref('');
let loaded: PDFDocumentProxy | undefined;
let loadingTask: PDFDocumentLoadingTask | undefined;
let tasks: RenderTask[] = [];
let generation = 0;
let loadGeneration = 0;
let resize: ResizeObserver | undefined;
let timer: ReturnType<typeof setTimeout> | undefined;
let renderedSize = '';
let renderingSize = '';
const drag = ref<{ page: number; endPage: number; startX: number; startY: number; x: number; y: number; clientX: number; clientY: number } | null>(null);
let scrollFrame = 0;
const dragRange = computed(() => drag.value && props.tool === 'select' ? gestureRange(props.document,
  { page: drag.value.page, x: drag.value.startX, y: drag.value.startY }, { page: drag.value.endPage, x: drag.value.x, y: drag.value.y }) : null);
const pageMeasures = computed(() => props.document.pages.map(p => props.document.measures.filter(m => m.page === p.index)));
// Validation and PDF geometry depend on edits, not the audio position. Keep
// them cached when only the playing overlay changes.
const pageOverlays = computed(() => pageMeasures.value.map((measures, page) => measures.map(measure => ({
  measure, ready: measurePlayable(measure), style: boxStyle(measure.bbox, page),
}))));
const playingBeats = computed(() => {
  const measure = props.document.measures[props.activeMeasure];
  if (!measure) return [];
  return props.activeBeats.map(p => measureVoices(measure)[p.voice]?.[p.beat]).filter((b): b is Beat => Boolean(b));
});

function boxStyle(box: number[], page: number) {
  const p = props.document.pages[page];
  return { left: `${box[0] / p.width * 100}%`, top: `${box[1] / p.height * 100}%`, width: `${(box[2] - box[0]) / p.width * 100}%`, height: `${(box[3] - box[1]) / p.height * 100}%` };
}

function selected(measure: Measure) {
  const range = dragRange.value || props.selection;
  return range && measure.index >= range[0] && measure.index <= range[1];
}

function dragBox(page: number) {
  const d = drag.value;
  if (!d || page < Math.min(d.page, d.endPage) || page > Math.max(d.page, d.endPage)) return null;
  const p = props.document.pages[page];
  if (d.page === d.endPage) return [Math.min(d.startX, d.x), Math.min(d.startY, d.y), Math.max(d.startX, d.x), Math.max(d.startY, d.y)];
  const forward = d.endPage > d.page;
  if (page === d.page) return forward ? [d.startX, d.startY, p.width, p.height] : [0, 0, d.startX, d.startY];
  if (page === d.endPage) return forward ? [0, 0, d.x, d.y] : [d.x, d.y, p.width, p.height];
  return [0, 0, p.width, p.height];
}

function updateDrag(clientX: number, clientY: number) {
  if (!drag.value || !holder.value) return;
  const frames = [...holder.value.querySelectorAll<HTMLElement>('.pdf-page')];
  const frame = props.tool === 'select' ? frames.map(element => ({ element, rect: element.getBoundingClientRect() }))
    .sort((a, b) => Math.max(a.rect.top - clientY, clientY - a.rect.bottom, 0) - Math.max(b.rect.top - clientY, clientY - b.rect.bottom, 0))[0]?.element : frames[drag.value.page];
  if (!frame) return;
  const page = Number(frame.dataset.page);
  Object.assign(drag.value, { ...point({ clientX, clientY } as PointerEvent, page), endPage: page, clientX, clientY });
}

function scrollDrag() {
  if (!drag.value || !holder.value || props.tool !== 'select') return;
  const scroller = holder.value.closest<HTMLElement>('.score-scroll') || holder.value;
  const rect = scroller.getBoundingClientRect(), y = drag.value.clientY;
  const delta = y < rect.top + 55 ? -Math.min(22, (rect.top + 55 - y) / 3) : y > rect.bottom - 55 ? Math.min(22, (y - rect.bottom + 55) / 3) : 0;
  if (delta) { scroller.scrollTop += delta; updateDrag(drag.value.clientX, y); }
  scrollFrame = requestAnimationFrame(scrollDrag);
}

function cancelDrag() { drag.value = null; cancelAnimationFrame(scrollFrame); }

function point(event: PointerEvent, page: number) {
  const frame = holder.value!.querySelector<HTMLElement>(`[data-page="${page}"]`)!;
  const rect = frame.getBoundingClientRect();
  const p = props.document.pages[page];
  return { x: Math.max(0, Math.min(p.width, (event.clientX - rect.left) / rect.width * p.width)), y: Math.max(0, Math.min(p.height, (event.clientY - rect.top) / rect.height * p.height)) };
}

function start(event: PointerEvent, page: number) {
  if (event.button !== 0) return;
  event.preventDefault();
  const p = point(event, page);
  drag.value = { page, endPage: page, startX: p.x, startY: p.y, ...p, clientX: event.clientX, clientY: event.clientY };
  (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
  cancelAnimationFrame(scrollFrame);
  scrollFrame = requestAnimationFrame(scrollDrag);
}

function move(event: PointerEvent, page: number) {
  if (drag.value?.page !== page) return;
  updateDrag(event.clientX, event.clientY);
}

function finish(event: PointerEvent, page: number) {
  const d = drag.value;
  if (!d || d.page !== page) return;
  updateDrag(event.clientX, event.clientY);
  cancelAnimationFrame(scrollFrame);
  if (props.tool === 'select' && d.page !== d.endPage) {
    const range = dragRange.value;
    if (range) { emit('select', ...range); emit('inspect', range[0]); }
    cancelDrag(); return;
  }
  const x0 = Math.min(d.startX, d.x), x1 = Math.max(d.startX, d.x);
  const y0 = Math.min(d.startY, d.y), y1 = Math.max(d.startY, d.y);
  const click = Math.abs(d.x - d.startX) + Math.abs(d.y - d.startY) < props.document.pages[page].width * 0.012;
  if (props.tool === 'add') {
    if (!click) emit('layout', { type: 'add', page, box: [x0, y0, x1, y1] });
    drag.value = null;
    return;
  }
  const hits = pageMeasures.value[page].filter(m => click
    ? d.x >= m.bbox[0] && d.x <= m.bbox[2] && d.y >= m.bbox[1] && d.y <= m.bbox[3]
    : m.bbox[0] < x1 && m.bbox[2] > x0 && m.bbox[1] < y1 && m.bbox[3] > y0);
  if (hits.length) {
    if (props.tool === 'split' || props.tool === 'remove') {
      if (click) emit('layout', props.tool === 'split' ? { type: 'split', index: hits[0].index, x: d.x } : { type: 'remove', index: hits[0].index });
      drag.value = null;
      return;
    }
    if (event.shiftKey && props.selection) emit('select', Math.min(props.selection[0], hits[0].index), Math.max(props.selection[1], hits.at(-1)!.index));
    else emit('select', hits[0].index, hits.at(-1)!.index);
    emit('inspect', hits[0].index);
  }
  drag.value = null;
}

function highlight(beat: Beat) {
  if (!beat.notes.length) return null;
  return [Math.min(...beat.notes.map(n => n.bbox[0])) - 2, Math.min(...beat.notes.map(n => n.bbox[1])) - 2, Math.max(...beat.notes.map(n => n.bbox[2])) + 2, Math.max(...beat.notes.map(n => n.bbox[3])) + 2];
}

async function render() {
  if (!loaded || !holder.value || holder.value.clientWidth < 1) return;
  const pdfDocument = loaded;
  const container = holder.value;
  const canvases = [...container.querySelectorAll<HTMLCanvasElement>('canvas[data-canvas]')];
  if (canvases.length !== pdfDocument.numPages) return;
  const widths = canvases.map(canvas => Math.min(1100, canvas.parentElement!.clientWidth));
  if (widths.some(width => width < 1)) return;
  const pixelRatio = Math.min(devicePixelRatio, 1.7);
  const sizeKey = `${loadGeneration}:${pixelRatio}:${widths.join(',')}`;
  // ResizeObserver also reports height changes and hide/show transitions.
  // Reusing an intact bitmap at the same size avoids repainting every PDF
  // page while the audio thread is feeding the player.
  if (sizeKey === renderedSize || sizeKey === renderingSize) return;
  // Starting a different render replaces the canvases progressively; the
  // previous completed size is no longer an intact bitmap cache.
  renderedSize = '';
  renderingSize = sizeKey;
  const token = ++generation;
  tasks.forEach(t => t.cancel());
  tasks = [];
  let complete = true;
  try {
    for (let index = 0; index < pdfDocument.numPages; index++) {
      if (token !== generation) return;
      try {
        const page = await pdfDocument.getPage(index + 1);
        if (token !== generation) return;
        const canvas = canvases[index];
        if (canvas.parentElement!.clientWidth < 1) return;
        const original = page.getViewport({ scale: 1 });
        const viewport = page.getViewport({ scale: widths[index] / original.width * pixelRatio });
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        delete canvas.dataset.renderedDocument;
        const task = page.render({ canvas, viewport });
        tasks.push(task);
        await task.promise;
        if (token === generation) canvas.dataset.renderedDocument = props.document.id;
      } catch (e) {
        if (token !== generation) return;
        complete = false;
        if ((e as Error).name !== 'RenderingCancelledException') {
          error.value = `PDF 页面显示失败：${(e as Error).message}`;
          emit('error', error.value);
        }
      }
    }
    if (complete && token === generation) renderedSize = sizeKey;
  } finally {
    if (token === generation) renderingSize = '';
  }
}

watch(() => props.pdf, async bytes => {
  const token = ++loadGeneration;
  generation++;
  renderedSize = '';
  renderingSize = '';
  tasks.forEach(t => t.cancel());
  const previous = loadingTask;
  loadingTask = undefined;
  loaded = undefined;
  if (previous) await previous.destroy();
  if (token !== loadGeneration) return;
  error.value = '';
  try {
    const task = getDocument({ data: new Uint8Array(bytes) });
    loadingTask = task;
    const result = await task.promise;
    if (token !== loadGeneration) { await task.destroy(); return; }
    loaded = result;
    await nextTick();
    await render();
  } catch (e) { if (token === loadGeneration) { error.value = `无法显示 PDF：${(e as Error).message}`; emit('error', error.value); } }
}, { immediate: true });

watch(() => props.tool, cancelDrag);
watch(() => props.pdf, cancelDrag);
watch(() => props.activeMeasure, index => {
  if (!props.follow || index < 0) return;
  holder.value?.querySelector(`[data-measure="${index}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
});

function queueRender() { clearTimeout(timer); timer = setTimeout(render, 180); }

function focusMeasure(index: number) {
  const overlay = holder.value?.querySelector<HTMLElement>(`[data-measure="${index}"]`);
  overlay?.focus({ preventScroll: true });
  overlay?.scrollIntoView({ block: 'center' });
}
defineExpose({ focusMeasure });

onMounted(() => {
  resize = new ResizeObserver(queueRender);
  if (holder.value) resize.observe(holder.value);
  window.addEventListener('resize', queueRender);
});
onBeforeUnmount(() => { cancelDrag(); loadGeneration++; generation++; resize?.disconnect(); window.removeEventListener('resize', queueRender); clearTimeout(timer); tasks.forEach(t => t.cancel()); void loadingTask?.destroy().catch(() => {}); loadingTask = undefined; loaded = undefined; });
</script>

<template>
  <div ref="holder" class="pdf-pages">
    <div v-if="error" class="notice error">{{ error }}</div>
    <div v-for="page in document.pages" :key="page.index" class="page-block">
      <div class="page-caption"><span>第 {{ page.index + 1 }} 页</span><span>{{ page.kind === 'image' ? '图片谱 · 识谱草稿需核对' : '原始 PDF' }}</span></div>
      <div class="pdf-page" :class="{ marking: tool !== 'select' }" :data-page="page.index" :style="{ aspectRatio: `${page.width} / ${page.height}` }"
        @pointerdown="start($event, page.index)" @pointermove="move($event, page.index)" @pointerup="finish($event, page.index)" @pointercancel="cancelDrag">
        <canvas :data-canvas="page.index" aria-label="原始吉他谱页面" />
        <button v-for="{ measure, ready, style } in pageOverlays[page.index]" :key="measure.id" type="button" class="measure-overlay"
          :class="{ selected: selected(measure), review: !ready, playing: activeMeasure === measure.index }"
          :style="style" :data-measure="measure.index"
          :aria-label="`第 ${measure.number} 小节，${ready ? '可练习' : '待校正'}`"
          @keydown.enter="emit('select', measure.index, measure.index); emit('inspect', measure.index)">
          <span class="measure-label">{{ measure.number }}</span>
        </button>
        <template v-if="activeMeasure >= 0 && document.measures[activeMeasure]?.page === page.index">
          <template v-for="(beat, index) in playingBeats" :key="index"><div v-if="(!document.measures[activeMeasure]?.source || ['vector', 'optical'].includes(document.measures[activeMeasure]?.source || '')) && highlight(beat)" class="note-highlight" :style="boxStyle(highlight(beat)!, page.index)" /></template>
        </template>
        <div v-if="dragBox(page.index)" class="drag-box" :style="boxStyle(dragBox(page.index)!, page.index)" />
      </div>
    </div>
  </div>
</template>
