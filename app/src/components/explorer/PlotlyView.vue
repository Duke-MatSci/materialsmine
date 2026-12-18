<template>
  <div ref="root" class="plotly-view">
    <!-- The server stamps its figure notices (fit quality, decimation, grid
         suggestion, transform and pole-drop notes) as plotly annotations named
         'figure-notice', one per line above the plot. Plotly cannot wrap
         annotation text, so they are lifted out of the figure and shown here
         as page text, which wraps with the column: between words, except
         that the fit-quality readout wraps only between its groups of stats
         (see groupNoticeParts). -->
    <div v-if="notices.length" class="plotly-view__notices" :style="noticeInset">
      <p v-for="(parts, i) in notices" :key="i" class="plotly-view__notice">
        <template v-for="(part, j) in parts" :key="j">
          <span :class="{ 'plotly-view__notice-group': parts.length > 1 }">{{ part }}</span>{{ j < parts.length - 1 ? ' ' : '' }}
        </template>
      </p>
    </div>
    <div ref="plotlyView"></div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';
import Plotly from 'plotly.js/dist/plotly.min.js';
import {
  splitChart,
  buildLayout,
  heightCorrection,
  figureRoom,
  NARROW_WIDTH,
  MAX_HEIGHT_PASSES,
  RESIZE_DEBOUNCE_MS,
} from '@/composables/useDynamfitPlotSizing';

defineOptions({
  name: 'PlotlyView',
});

interface Props {
  chart?: any;
}

const props = defineProps<Props>();

const root = ref<HTMLElement>();
const plotlyView = ref<HTMLElement>();

// Sizing. The figure fills the width of its column and follows it as the
// column changes. Height follows width through the plot AREA, so the curves
// keep their shape and anything outside it (a legend moved below the plot,
// wider tick labels) makes the figure taller instead of squeezing the curves.
// The rules live in useDynamfitPlotSizing; this component measures and draws.

const config = {};

// What plotly draws, and the server's stamps lifted out as page text.
const chartParts = computed(() => splitChart(props.chart));
const notices = computed(() => chartParts.value.notices);

// Notices end flush with the plot area's right edge, where the figure used to
// anchor them, not with the legend beyond it.
const plotRightInset = ref(0);
const noticeInset = computed(() => ({ paddingRight: `${plotRightInset.value}px` }));

// The first draw sizes the plot area from estimated margins. Plotly then
// widens them for the legend and tick labels, so measure what it drew and
// correct the height until the plot area settles (two passes in practice).
// The right inset is read after every draw, the last one included.
const correctHeight = async (el: any, legendBelow: boolean) => {
  for (let pass = 0; ; pass++) {
    const full = el._fullLayout;
    if (!full?._size) return;
    plotRightInset.value = Math.round(full._size.r);
    if (pass === MAX_HEIGHT_PASSES) return;
    const update = heightCorrection(full._size, full.height, firstScreenRoom(), legendBelow);
    if (!update) return;
    await Plotly.relayout(el, update);
  }
};

// Room from the figure's top to the window bottom on the page's first screen:
// content scrolled to the top and the toolbar shown, so neither scrolling nor
// the toolbar hiding (which lifts the scroller) changes the cap. Below the
// stacked-layout width the room is the whole window (see figureRoom).
const firstScreenRoom = (): number => {
  const el = plotlyView.value;
  if (!el) return window.innerHeight;
  const top = el.getBoundingClientRect().top;
  const scroller = el.closest('.md-app-scroller') as HTMLElement | null;
  const lift = scroller ? parseFloat(getComputedStyle(scroller).marginTop) || 0 : 0;
  const scrolled = scroller ? scroller.scrollTop : window.scrollY;
  return figureRoom(window.innerWidth, window.innerHeight, top + scrolled - lift);
};

let lastWidth = 0;

const draw = async (fresh: boolean) => {
  const el = plotlyView.value;
  const width = Math.floor(root.value?.clientWidth ?? 0);
  // A column that is not laid out yet has no width; the resize observer
  // calls back once it does.
  if (!el || width <= 0) return;
  lastWidth = width;
  const { data, layout } = chartParts.value;
  const sized = buildLayout(layout, width, firstScreenRoom());
  // A new chart starts fresh; a resize redraws in place and keeps the user's
  // zoom (buildLayout sets a constant uirevision).
  if (fresh) {
    await Plotly.newPlot(el, data, sized, config);
  } else {
    await Plotly.react(el, data, sized, config);
  }
  await correctHeight(el, width < NARROW_WIDTH);
};

// Draws run one at a time, in order. A failed draw is logged and does not
// block the ones queued after it.
let pending: Promise<void> = Promise.resolve();
const queueDraw = (fresh: boolean) => {
  pending = pending.then(() => draw(fresh)).catch((err) => console.error(err));
};

let resizeTimer: number | undefined;
const scheduleResize = () => {
  window.clearTimeout(resizeTimer);
  resizeTimer = window.setTimeout(() => queueDraw(false), RESIZE_DEBOUNCE_MS);
};

let observer: ResizeObserver | undefined;

onMounted(() => {
  queueDraw(true);
  // The column can change width without the window doing so (the settings
  // panel moving at a breakpoint). Height changes are ours, so skip them.
  observer = new ResizeObserver((entries) => {
    const width = Math.floor(entries[0]?.contentRect.width ?? 0);
    if (width !== lastWidth) scheduleResize();
  });
  if (root.value) observer.observe(root.value);
  // The height cap depends on the window height, which the observer misses.
  window.addEventListener('resize', scheduleResize);
});

onBeforeUnmount(() => {
  observer?.disconnect();
  window.removeEventListener('resize', scheduleResize);
  window.clearTimeout(resizeTimer);
  if (plotlyView.value) Plotly.purge(plotlyView.value);
});

watch(
  () => props.chart,
  () => queueDraw(true)
);
</script>

<style scoped>
.plotly-view {
  width: 100%;
}

/* Matches the in-figure captions these replace: plotly's font, 11px, gray,
   ragged left and flush right. */
.plotly-view__notices {
  padding-top: 0.5rem;
  text-align: right;
  color: gray;
  font-family: 'Open Sans', verdana, arial, sans-serif;
  font-size: 11px;
  line-height: 1.5;
}

/* Balanced lines, so a wrapped notice never leaves a word or two ("of 21")
   alone on its last line. Browsers without text-wrap fall back to greedy
   wrapping. */
.plotly-view__notice {
  margin: 0;
  text-wrap: balance;
}

/* Only a readout's stat groups are kept whole; a plain sentence (the grid
   suggestion, the decimation and transform notes) wraps between words. */
.plotly-view__notice-group {
  white-space: nowrap;
}
</style>
