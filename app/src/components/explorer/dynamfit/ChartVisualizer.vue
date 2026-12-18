<template>
  <div class="">
    <!-- Charts -->
    <div class="u_width--max utility-bg_border-dark u--b-rad">
      <md-tabs
        :md-active-tab="controlledTab"
        class="dynamfit-tabs form__stepper form__stepper-curate dialog-box_content u-reset-transform"
        md-dynamic-height
        @md-changed="onTabChanged"
      >
        <md-tab id="tab-home" md-label="Complex (ω)" class="u_relative">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.frequency">
            <b>Note:</b> {{ tabNotes.frequency }}
          </div>
          <PlotlyView :chart="dynamfitData['complex-chart']" key="1" />
        </md-tab>
        <md-tab id="tab-exp" md-label="Storage (ω), tan(δ)">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.frequency">
            <b>Note:</b> {{ tabNotes.frequency }}
          </div>
          <PlotlyView :chart="dynamfitData['complex-tand-chart']" key="2" />
        </md-tab>
        <md-tab id="tab-temp-new" md-label="Complex (T)" class="u_relative">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.temperature">
            <b>Note:</b> {{ tabNotes.temperature }}
          </div>
          <PlotlyView :chart="dynamfitData['complex-temp-chart']" key="3" />
        </md-tab>
        <md-tab id="tab-temp" md-label="Storage (T), tan(δ)">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.temperature">
            <b>Note:</b> {{ tabNotes.temperature }}
          </div>
          <PlotlyView :chart="dynamfitData['temp-tand-chart']" key="4" />
        </md-tab>
        <md-tab id="tab-relax" md-label="Relaxation (t)">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.relaxation">
            <b>Note:</b> {{ tabNotes.relaxation }}
          </div>
          <PlotlyView :chart="dynamfitData['relaxation-chart']" key="5" />
        </md-tab>
        <md-tab id="tab-spec" md-label="Discrete Spectrum">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.spectrum">
            <b>Note:</b> {{ tabNotes.spectrum }}
          </div>
          <PlotlyView :chart="dynamfitData['relaxation-spectrum-chart']" key="6" />
        </md-tab>
        <!-- Unicode has no subscript capital T, so the tab settles for the
             plain-text ₜ. The figure axis itself gets a true <sub>T</sub>
             (plotly renders HTML). -->
        <md-tab id="tab-shift" md-label="Shift Factor, aₜ(T)">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.shift">
            <b>Note:</b> {{ tabNotes.shift }}
          </div>
          <PlotlyView :chart="dynamfitData['shift-chart']" key="7" />

          <button
            class="md-button btn btn--primary u--b-rad"
            :disabled="!shiftTable.length"
            @click="downloadCsv(shiftTable, shiftCsvName)"
          >
            Download Shift Factors
          </button>
        </md-tab>
        <md-tab id="tab-upload" md-label="Uploaded Data">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.upload">
            <b>Note:</b> {{ tabNotes.upload }}
          </div>
          <TableComponent
            :tableData="upload"
            :emptyState="tabNotes.upload ? '' : undefined"
            sortBy="i"
          />

          <button
            class="md-button btn btn--primary u--b-rad"
            :disabled="!upload.length"
            @click="downloadCsv(upload, uploadCsvName)"
          >
            Download Data
          </button>
        </md-tab>
        <md-tab id="tab-Prony" md-label="Prony Coeff">
          <div class="dynamfit-note dynamfit-note--tab" v-if="tabNotes.prony">
            <b>Note:</b> {{ tabNotes.prony }}
          </div>
          <TableComponent
            :tableData="prony"
            :emptyState="tabNotes.prony ? '' : undefined"
            sortBy="i"
          />

          <button
            class="md-button btn btn--primary u--b-rad"
            :disabled="!prony.length"
            @click="downloadCsv(prony, pronyCsvName)"
          >
            Download Coefficients
          </button>
        </md-tab>
      </md-tabs>
    </div>

    <!-- File name bar -->
    <div v-if="fileUpload" class="dynamfit-file-bar">
      <!-- The server name is a mangled `<adjective_animal>-<ISO>-<original>`,
           so lead with what the user recognises and keep the real name in the
           tooltip. Truncation is CSS, not JS, so the tooltip stays complete. -->
      <span class="dynamfit-file-bar__name" :title="fileUpload">
        <strong>{{ fileMeta.label || fileMeta.originalName || fileUpload }}</strong>
        <span v-if="fileMeta.label && fileMeta.originalName" class="dynamfit-file-bar__file">
          {{ fileMeta.originalName }}
        </span>
      </span>
      <button
        class="btn btn--primary dynamfit-file-bar__change"
        @click.prevent="handleFileBarAction"
      >
        {{ sourceType === 'surprise' ? 'Surprise Me' : 'Change' }}
      </button>
    </div>

    <!-- Both tabs on a cross-domain axis are derived, not measured, so the
         provenance note belongs on each of them, not just the first. -->
    <div
      class="dynamfit-note dynamfit-note--below"
      v-if="isTempData && onFreqTab && freqChartsBuilt"
    >
      <b>Note:</b> The frequency response is computed from uploaded temperature data, using the
      selected shift factors
    </div>
    <div
      class="dynamfit-note dynamfit-note--below"
      v-if="isFrequencyData && onTempTab && tempChartsBuilt"
    >
      <b>Note:</b> The temperature response is computed from uploaded frequency data, using the
      selected shift factors
    </div>

  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useStore } from 'vuex';
import PlotlyView from '@/components/explorer/PlotlyView.vue';
import {
  blankTabNote,
  type ResultTab,
  type ShiftDomain
} from '@/composables/useDynamfitShiftSource';
import TableComponent from '@/components/explorer/TableComponent.vue';
import { downloadCsv, toCsvBaseName } from '@/composables/useCsvDownload';

defineOptions({
  name: 'ChartVisualizer',
});

interface DynamfitData {
  'complex-chart'?: unknown;
  'complex-tand-chart'?: unknown;
  'complex-temp-chart'?: unknown;
  'temp-tand-chart'?: unknown;
  'shift-chart'?: unknown;
  'relaxation-chart'?: unknown;
  'relaxation-spectrum-chart'?: unknown;
  mytable?: Record<string, unknown>[];
  'shift-table'?: Record<string, unknown>[];
  'upload-data'?: Record<string, unknown>[];
}

const activeTab = ref('');
const store = useStore();

const emit = defineEmits<{
  (e: 'change-file'): void;
  (e: 'surprise-me'): void;
}>();

const sourceType = computed(() => store.state.explorer.dynamfitSourceType);

const fileMeta = computed<{ label: string; originalName: string }>(
  () => store.state.explorer.dynamfitFileMeta ?? { label: '', originalName: '' }
);

const handleFileBarAction = (): void => {
  if (sourceType.value === 'surprise') {
    emit('surprise-me');
  } else {
    emit('change-file');
  }
};

const dynamfitData = computed<DynamfitData>(() => store.getters['explorer/getDynamfitData']);

const dynamfitDomain = computed<string>(() => store.getters['explorer/getDynamfitDomain']);

const prony = computed<Record<string, unknown>[]>(
  () => store.state.explorer.dynamfitData?.mytable ?? []
);

const upload = computed<Record<string, unknown>[]>(
  () => store.state.explorer.dynamfitData?.['upload-data'] ?? []
);

const shiftTable = computed<Record<string, unknown>[]>(
  () => store.state.explorer.dynamfitData?.['shift-table'] ?? []
);

const isFrequencyData = computed(() => {
  return dynamfitDomain.value === 'frequency' && dynamfitData.value['complex-chart'];
});

const isTempData = computed(() => {
  return dynamfitDomain.value === 'temperature' && dynamfitData.value['complex-temp-chart'];
});

// A chart key is always present in the response; what varies is whether it
// carries any traces. The server returns an empty figure for the cross-domain
// charts when no ω-T transform was requested, and for a temperature sweep's
// relaxation and spectrum charts too while it has no usable shift source.
const chartHasTraces = (key: keyof DynamfitData): boolean => {
  const chart = dynamfitData.value[key] as { data?: unknown[] } | undefined;
  return !!chart?.data?.length;
};

const freqChartsBuilt = computed(() => chartHasTraces('complex-chart'));
const tempChartsBuilt = computed(() => chartHasTraces('complex-temp-chart'));
const shiftChartBuilt = computed(() => chartHasTraces('shift-chart'));

const onFreqTab = computed(() => ['tab-home', 'tab-exp'].includes(activeTab.value));
const onTempTab = computed(() => ['tab-temp-new', 'tab-temp'].includes(activeTab.value));

const dynamfit = computed(() => store.getters['explorer/dynamfit']);

const dataLoaded = computed(() =>
  Object.keys(dynamfitData.value ?? {}).some((key) => key.endsWith('-chart'))
);

// Each tab's note is decided with that tab's own built flag, so the default
// tab has its note before md-tabs reports an active tab.
const tabNotes = computed<Record<ResultTab, string | null>>(() => {
  const domain = dataLoaded.value ? (dynamfitDomain.value as ShiftDomain) : null;
  const transformMethod = store.getters['explorer/getDynamfitTransformMethod'];
  const shiftFile = store.getters['explorer/getDynamfitManualFile'];
  const built: Record<ResultTab, boolean> = {
    frequency: freqChartsBuilt.value,
    temperature: tempChartsBuilt.value,
    shift: shiftChartBuilt.value,
    relaxation: chartHasTraces('relaxation-chart'),
    spectrum: chartHasTraces('relaxation-spectrum-chart'),
    prony: prony.value.length > 0,
    upload: upload.value.length > 0
  };
  const notes = {} as Record<ResultTab, string | null>;
  for (const tab of Object.keys(built) as ResultTab[]) {
    notes[tab] = blankTabNote({
      domain,
      tab,
      transformMethod,
      shiftFile,
      built: built[tab]
    });
  }
  return notes;
});
const fileUpload = computed(() => dynamfit.value?.fileUpload || '');

// Name exports after whatever the user recognises the dataset as, not after
// the mangled server-side upload name.
const csvBaseName = computed<string>(() =>
  toCsvBaseName(fileMeta.value.label || fileMeta.value.originalName || fileUpload.value)
);

const uploadCsvName = computed(() => `${csvBaseName.value}_data.csv`);
const pronyCsvName = computed(() => `${csvBaseName.value}_prony.csv`);
const shiftCsvName = computed(() => `${csvBaseName.value}_shift_factors.csv`);

const controlledTab = ref(dynamfitDomain.value === 'frequency' ? 'tab-home' : 'tab-temp-new');

const onTabChanged = (tabId: string): void => {
  activeTab.value = tabId;
  controlledTab.value = tabId;
};

watch(dynamfitData, (newVal, oldVal) => {
  const wasEmpty = !oldVal || !Object.keys(oldVal).length;
  const hasData = newVal && Object.keys(newVal).length > 0;
  // Cleared data means the session was reset (or the file changed): go back to
  // the first tab instead of leaving the last-viewed one selected.
  if (!hasData) {
    controlledTab.value = 'tab-home';
    activeTab.value = '';
    return;
  }

  if (wasEmpty) {
    controlledTab.value = dynamfitDomain.value === 'temperature' ? 'tab-temp-new' : 'tab-home';
  }
});

// The cross-domain charts are what an omega-T transform just produced, so an
// Update that applied one lands the user on them. Driven by the setting
// panel's explicit signal rather than by the data watcher above: a repaint
// from any other control (prony terms, smoothness, a new file) still carries
// the applied transform_method, and switching tabs under those would yank the
// user off whatever they were reading.
watch(
  () => store.state.explorer.dynamfitTransformTabRequest,
  () => {
    controlledTab.value = dynamfitDomain.value === 'frequency' ? 'tab-temp-new' : 'tab-home';
  }
);
</script>
