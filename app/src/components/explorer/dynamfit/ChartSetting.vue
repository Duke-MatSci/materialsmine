<template>
  <div class="u_width--max utility-bg_border-dark md-card-header u--b-rad">
    <label class="form-label md-subheading">
      <div class="u_margin-bottom-small" v-if="!updateControls">
        Begin by uploading your viscoelastic dataset or selecting from existing entries.
      </div>
      <div class="u_margin-bottom-small" v-else>
        To start over, hit reset to clear all selections and begin fresh.
      </div>
    </label>

    <!-- Reset bar when data loaded -->
    <div v-if="updateControls" class="dynamfit-reset-bar" @click="resetAll">
      <div class="dynamfit-reset-bar__status">
        <md-icon class="dynamfit-reset-bar__pulse">fiber_manual_record</md-icon>
        <span>Session active</span>
      </div>
      <button class="dynamfit-reset-bar__action">
        <md-icon class="dynamfit-reset-bar__icon">restart_alt</md-icon>
        <span>Reset</span>
      </button>
    </div>

    <!-- Domain -->
    <div class="viz-u-mgbottom-big">
      <label class="md-body-2">Input data domain</label>
      <div class="dynamfit-domain-switcher">
        <button
          :class="[
            'dynamfit-domain-switcher__option',
            selectedProperty === 'frequency' ? 'dynamfit-domain-switcher__option--active' : '',
          ]"
          @click="selectedProperty = 'frequency'"
        >
          <md-icon class="dynamfit-domain-switcher__icon">ssid_chart</md-icon>
          <span>Frequency</span>
        </button>
        <button
          :class="[
            'dynamfit-domain-switcher__option',
            selectedProperty === 'temperature' ? 'dynamfit-domain-switcher__option--active' : '',
          ]"
          @click="selectedProperty = 'temperature'"
        >
          <md-icon class="dynamfit-domain-switcher__icon">thermostat</md-icon>
          <span>Temperature</span>
        </button>
      </div>
    </div>

    <!-- Data Source (collapsible) -->
    <div class="viz-u-mgbottom-sm">
      <div
        class="u_pointer"
        style="display: flex; align-items: center; width: 100%"
        @click="cDataSourceOpen = !cDataSourceOpen"
      >
        <label class="md-body-2 u_pointer">Data Source</label>
        <md-icon style="margin-left: auto; margin-right: 0">{{
          cDataSourceOpen ? 'expand_less' : 'expand_more'
        }}</md-icon>
      </div>
      <template v-if="cDataSourceOpen">
        <!-- Compact source buttons when no dataType selected -->
        <template v-if="!dataType">
          <div class="dynamfit-source-grid u_margin-bottom-small">
            <button class="dynamfit-source-btn" @click="cSelectSource('upload')">
              <md-icon style="margin-left: 0; margin-right: 0.25rem">cloud_upload</md-icon>
              Upload File
            </button>
            <button
              class="dynamfit-source-btn disabled"
              disabled
              aria-disabled="true"
              title="Temporarily unavailable"
            >
              <md-icon style="margin-left: 0; margin-right: 0.25rem">manage_search</md-icon>
              Explore XML
            </button>
          </div>
          <div class="dynamfit-source-grid u_margin-bottom-small">
            <button class="dynamfit-source-btn" @click="cSelectSource('popular')">
              <md-icon style="margin-left: 0; margin-right: 0.25rem">star</md-icon>
              Popular Polymers
            </button>
            <button class="dynamfit-source-btn" @click="cSelectSource('surprise')">
              <md-icon style="margin-left: 0; margin-right: 0.25rem">shuffle</md-icon>
              Surprise Me
            </button>
          </div>
          <span class="dynamfit-hint">Explore XML is temporarily unavailable.</span>
        </template>

        <!-- Upload sub-panel -->
        <template v-if="dataType === 'upload'">
          <div class="dynamfit-shift-upload">
            <template v-if="!dynamfit.fileUpload">
              <p class="dynamfit-shift-upload__label">
                Upload a viscoelastic data file (CSV, TSV, or TXT) with {{ cAxisLabel }}, G' (Pa), G" (Pa).
              </p>
              <div class="form__file-input">
                <div class="md-theme-default">
                  <label class="btn btn--primary u--b-rad" for="C_Viscoelastic_Data">
                    <p class="md-body-1">Upload File</p>
                  </label>
                  <div class="md-file">
                    <input
                      @change="onInputChange"
                      accept=".csv, .tsv, .txt"
                      type="file"
                      name="C_Viscoelastic_Data"
                      id="C_Viscoelastic_Data"
                    />
                  </div>
                </div>
              </div>
            </template>
            <template v-else>
              <span class="md-caption md-success viz-u-display__show">{{
                dynamfit.fileUpload
              }}</span>
            </template>
          </div>
          <div class="dynamfit-format">
            <div
              class="u_pointer"
              style="display: flex; align-items: center; width: 100%"
              @click="cFormatOpen = !cFormatOpen"
            >
              <label class="md-body-2 u_pointer">Expected data source file format</label>
              <md-icon style="margin-left: auto; margin-right: 0">{{
                cFormatOpen ? 'expand_less' : 'expand_more'
              }}</md-icon>
            </div>
            <template v-if="cFormatOpen">
              <div class="dynamfit-format__body">
                <p>
                  Columns are read by position and count. A header row is optional and is
                  ignored entirely.
                </p>
                <ul class="dynamfit-format__shapes">
                  <li>{{ cAxisLabel }} · G' · G"</li>
                  <li>{{ cAxisLabel }} · G' · G" · Error</li>
                  <li>{{ cAxisLabel }} · G' · G" · G' Error · G" Error</li>
                </ul>
                <p>
                  Units are not checked.
                  <template v-if="isFrequencyDomain">
                    Frequency is taken as angular frequency in rad/s.
                  </template>
                  The moduli keep whatever units and kind of modulus you supply; they are
                  labelled G and Pa regardless.
                </p>
                <p>
                  Error is an <b>absolute standard deviation in Pa</b> — the same units as
                  the moduli, not a fraction or a percent. If G' is 1e9 Pa, a 5%
                  uncertainty is <b>5e7</b>, not 0.05.
                </p>
                <p>
                  Every error value must be greater than 0. Error columns set the fit
                  weights (1/σ), and the setting below becomes an Error Scale that
                  multiplies them. They are not drawn on the data points, but they
                  feed the ±1σ bands drawn around the fit.
                </p>
              </div>
            </template>
          </div>
          <!-- Template downloads sit at the upload level, not buried inside
               the format explainer above. -->
          <div class="u_display-flex u_centralize_content" style="gap: 0.5rem; flex-wrap: wrap">
            <a class="btn-text btn--noradius" href="/dynamfit-template.tsv" download>
              <span class="md-body-1">Download Template</span>
            </a>
            <HelpPopover label="Template format">{{ downloadTitle() }}</HelpPopover>
            <a class="btn-text btn--noradius" href="/dynamfit-template-error.tsv" download>
              <span class="md-body-1">Download Template with Error Columns</span>
            </a>
          </div>
          <div class="u_display-flex u_centralize_content">
            <button @click="cGoBackToMain" class="btn btn--primary u--b-rad">Back</button>
          </div>
        </template>

        <!-- Popular Polymer sub-panel -->
        <template v-if="dataType === 'popular'">
          <label class="md-body-2">Select a polymer data file</label>
          <div class="dynamfit-polymer-grid">
            <div
              v-for="file in popularPolymerFiles"
              :key="file.path"
              class="dynamfit-polymer-grid__item"
            >
              <md-radio v-model="selectedPolymerFile" :value="file.path">
                {{ file.label }}
              </md-radio>
            </div>
          </div>
          <div class="u_display-flex u_centralize_content" style="gap: 0.5rem">
            <button @click="cGoBackToMain" class="btn btn--tertiary u--b-rad">Back</button>
            <button
              :disabled="!selectedPolymerFile"
              :class="{ disabled: !selectedPolymerFile }"
              class="btn btn--primary u--b-rad"
              @click="loadPopularPolymer"
            >
              Load
            </button>
          </div>
        </template>

        <!-- Explore sub-panel -->
        <template v-if="dataType === 'explore'">
          <div class="u_display-flex u_centralize_content u_margin-bottom-small">
            <div class="u_display-flex u--layout-flex-column grid_gap-smaller utility-half-width">
              <label>Response Limit</label>
              <input
                class="form__input form__input--adjust utility-padding-sm"
                type="number"
                v-model.number="limit"
                min="1"
              />
            </div>
          </div>
          <div
            class="u_display-flex u_centralize_content u_margin-bottom-small"
            style="gap: 0.5rem"
          >
            <button
              @click="cGoBackToMain"
              v-if="!optionalChaining(() => results?.xmls?.length)"
              class="btn btn--tertiary u--b-rad"
            >
              Back
            </button>
            <button @click="search" class="btn btn--primary u--b-rad">Search</button>
          </div>

          <div v-if="optionalChaining(() => results?.xmls?.length) && !currentItem">
            <h3 v-if="(results.counts ?? 0) > limit">
              Results ({{ currentPage * limit }} of {{ results.counts ?? 0 }})
            </h3>
            <h3 v-else>Results ({{ currentPage }} of {{ results.counts ?? 0 }})</h3>
            <hr />
            <div class="list-container">
              <div
                v-for="item in results.xmls"
                :key="item.id"
                class="u_display-flex grid_gap-small u_margin-bottom-small"
              >
                <input type="radio" :id="'c_' + item.id" :value="item" v-model="currentItem" />
                <label :for="'c_' + item.id">{{ item.title }}</label>
              </div>
            </div>
            <Pagination
              v-if="totalPages > 1 && !currentItem"
              :cpage="currentPage"
              :tpages="totalPages"
              @go-to-page="goToPage"
            />
          </div>

          <div v-if="currentItem">
            <h3>
              {{ currentItem.title }}
              <span class="u--color-grey-sec u--margin-neg md-body-1"
                >({{ currentItem.contains.length }} viscoelastic data)</span
              >
            </h3>
            <hr />
            <div class="list-container">
              <div
                v-for="(item, index) in currentItem.contains"
                :key="'c_' + index"
                class="u_display-flex grid_gap-small u_margin-bottom-small"
              >
                <input
                  type="radio"
                  :id="'c_prop_' + index"
                  :value="{ ...item, index: index }"
                  v-model="selectedItemProperty"
                />
                <label :for="'c_prop_' + index">
                  <span class="u_display-flex u--layout-flex-column">
                    <strong>Description:</strong> {{ item.property }}
                  </span>
                  <span class="u--color-grey-sec u--margin-neg md-body-1">
                    <strong>Table:</strong> {{ item.table }}
                  </span>
                </label>
              </div>
            </div>
            <button @click="goBack" class="select-btn btn btn--primary u--margin-rightlg">
              Go Back
            </button>
            <button @click="handleSelect" class="select-btn btn btn--primary">Select</button>
          </div>

          <div
            v-if="optionalChaining(() => results?.xmls?.length)"
            class="u_display-flex u_centralize_content"
          >
            <button @click="cGoBackToMain" class="btn btn--primary u--b-rad">Back</button>
          </div>
        </template>
      </template>
    </div>

    <!-- Fitting Method -->
    <!-- <div>
      <label for="model" class="md-body-2">Select Fitting Method</label>
      <div class="md-field viz-u-mgbottom-big">
        <select
          :disabled="disableInput"
          v-model="dynamfit.model"
          :class="[disableInput ? 'nuplot-masked' : '', 'form__select u--b-rad']"
          name="model"
          id="model"
        >
          <option value="Linear">Linear</option>
          <option value="LASSO">LASSO</option>
          <option value="Ridge">Ridge</option>
        </select>
      </div>
    </div> -->

    <!-- Relaxation Grid Size Slider (sent as number_of_prony) -->
    <div
      v-if="!disableInput && (selectedProperty !== 'temperature' || cTtspApplied)"
      class="viz-u-mgbottom-sm"
    >
      <label for="prony" class="md-body-2">
        Relaxation Grid Size <span>[{{ cPronyShown }}]</span>
        <HelpPopover label="Relaxation grid size">
          How many log-spaced relaxation times the fit may choose from; the default is about
          3 per decade. It is an upper bound: the fit keeps only the terms it needs.
        </HelpPopover>
      </label>
      <div class="nuplot-range-slider u--margin-centered u_centralize_text viz-u-postion__rel">
        <input
          :disabled="disableInput"
          @mouseenter="showToolTip = true"
          @mouseleave="showToolTip = false"
          name="prony"
          :value="cPronyShown"
          @input="onPronyTermsInput"
          @change="onPronyTermsChange"
          type="range"
          min="1"
          :max="cPronyMax"
          :class="[disableInput ? 'nuplot-masked' : '']"
          class="nuplot-range-slider u--layout-width u--margin-centered u_centralize_text viz-u-postion__abs utility-transparentbg"
        />
        <div
          :style="{ left: `${cPronyTooltipLeft}%` }"
          v-if="showToolTip || pronyDrag !== null"
          class="u_margin-top-med viz-u-display__show nuplot-slider-tooltip"
          id="parame-selector-slider-id"
        >
          {{ cPronyShown }}
        </div>
      </div>
      <div class="u--layout-flex u--layout-flex-justify-sb u--color-grey-sec">
        <div>1</div>
        <div>{{ cPronyMax }}</div>
      </div>
    </div>

    <!-- Smoothness/RelError + ω-T Transformation -->
    <div class="viz-u-mgbottom-sm">
      <div
        v-if="!disableInput && (selectedProperty !== 'temperature' || cTtspApplied)"
        class="u--layout-flex u--layout-flex-justify-sb grid_gap-small u_margin-bottom-small"
      >
        <div class="u_display-flex u--layout-flex-column grid_gap-smaller">
          <label for="smoothnessC" class="md-body-2">
            Smoothness
            <HelpPopover label="Smoothness">
              Penalty on curvature of the relaxation spectrum. Larger values give a smoother
              spectrum; 0 disables smoothing.
            </HelpPopover>
          </label>
          <input
            :disabled="disableInput"
            v-model.number="smoothness"
            :class="[disableInput ? 'nuplot-masked' : '', 'form__input form__input--flat']"
            type="number"
            name="smoothness"
            id="smoothnessC"
            :min="SMOOTHNESS_MIN"
            :max="SMOOTHNESS_MAX"
            :step="SMOOTHNESS_STEP"
          />
        </div>
        <div class="u_display-flex u--layout-flex-column grid_gap-smaller">
          <!-- One widget slot, two modes: the same knob reads as a relative
               error when the fit synthesizes sigma from |G*|, and as a plain
               multiplier on the file's own error columns when it has them. -->
          <label v-if="cHasErrorColumns" for="errorScaleC" class="md-body-2">
            Error Scale
            <HelpPopover label="Error Scale">
              Multiplies the error columns supplied by your file: 1.0 uses them exactly
              as given, 2.0 doubles every σ. Point-to-point weighting still comes from
              the file; this only scales it, which shifts χ²/dof and the smoothness
              trade-off.
            </HelpPopover>
          </label>
          <label v-else for="relativeErrorC" class="md-body-2">
            Relative Error (%)
            <HelpPopover label="Relative Error">
              Assumed measurement uncertainty as a percentage: the fit weights each point by
              ΔG = (Relative Error ÷ 100) × |G*|. Ignored when your file supplies its own
              error column(s).
            </HelpPopover>
          </label>
          <input
            v-if="cHasErrorColumns"
            :disabled="disableInput"
            v-model.number="errorScale"
            :class="[
              disableInput ? 'nuplot-masked' : '',
              'form__input form__input--flat',
            ]"
            type="number"
            name="errorScale"
            id="errorScaleC"
            min="0"
            max="100"
            :step="ERROR_SCALE_STEP"
          />
          <input
            v-else
            :disabled="disableInput"
            v-model.number="relativeErrorPercent"
            :class="[
              disableInput ? 'nuplot-masked' : '',
              'form__input form__input--flat',
            ]"
            type="number"
            name="relativeError"
            id="relativeErrorC"
            min="0"
            max="200"
            :step="PERCENT_INPUT_STEP"
          />
        </div>
      </div>
      <div
        v-if="!disableInput"
        style="display: flex; justify-content: space-between; align-items: center"
      >
        <md-checkbox v-model="ttsp" class="u--layout-flex viz-u-mgup-sm viz-u-mgbottom-sm">
          ω-T Transformation
        </md-checkbox>
        <!-- <md-checkbox
          :disabled="disableInput"
          v-model="dynamfit.fitSettings"
          :class="[
            disableInput ? 'nuplot-masked' : '',
            'u--layout-flex viz-u-mgup-sm viz-u-mgbottom-sm',
          ]"
        >
          Show Basis Functions
        </md-checkbox> -->
      </div>

      <!-- ω-T config (expands when checkbox is checked) -->
      <template v-if="ttsp">
        <div
          class="u_pointer"
          style="display: flex; align-items: center; width: 100%; margin-top: 1rem"
          @click="cShiftSourceOpen = !cShiftSourceOpen"
        >
          <label class="md-body-2 u_pointer">Shift Factors</label>
          <md-icon style="margin-left: auto; margin-right: 0">{{
            cShiftSourceOpen ? 'expand_less' : 'expand_more'
          }}</md-icon>
        </div>
        <template v-if="cShiftSourceOpen">
          <div class="u--margin-neg">
            <md-radio
              v-if="cShiftSources.includes('BT')"
              id="cTransformMethodBT"
              v-model="transformMethod"
              value="BT"
            >
              Booij–Thoone
            </md-radio>
            <md-radio id="cTransformMethodManual" v-model="transformMethod" value="manual">
              Shift-factor file
            </md-radio>
          </div>

          <!-- Booij–Thoone's one setting: where a_T = 1. -->
          <div v-if="isBT" class="u_display-flex u--layout-flex-column grid_gap-smaller">
            <label for="referenceTemperatureC" class="md-body-2">Reference Temperature (°C)</label>
            <div class="u--layout-flex u--layout-flex-justify-sb u_centralize_items">
              <input
                v-model="referenceTemperature"
                :disabled="referenceEstimated"
                class="form__input form__input--flat form__input--half"
                type="text"
                name="referenceTemperature"
                id="referenceTemperatureC"
              />
              <md-checkbox v-model="referenceEstimated" class="u_margin-none">
                Use tan δ peak
              </md-checkbox>
            </div>
          </div>

          <!-- Shift-factor file: its name, then the upload box -->
          <template v-if="isShiftFile">
            <div class="md-alert md-alert--info utility-margin-top">
              <md-icon class="md-alert-icon u--color-primary u_margin-right-small">info</md-icon>
              <span class="md-alert-content" v-if="mFile">
                <strong>Filename:</strong> {{ reduceDescription(mFile, 15, true) }}
              </span>
              <span class="md-alert-content" v-else>
                <strong>Filename:</strong> No file uploaded yet.
              </span>
            </div>
            <div class="dynamfit-shift-upload">
              <p class="dynamfit-shift-upload__label">
                Upload a shift-factor file (2 columns: Temperature in °C, a_T)
              </p>
              <template v-if="!mFile">
                <div class="form__file-input">
                  <div class="md-theme-default">
                    <label class="btn btn--primary u--b-rad" for="C_Shift_Factor_File">
                      <p class="md-body-1">Upload Shift File</p>
                    </label>
                    <div class="md-file">
                      <input
                        @change="onShiftFileChange"
                        accept=".csv, .tsv, .txt"
                        type="file"
                        name="C_Shift_Factor_File"
                        id="C_Shift_Factor_File"
                      />
                    </div>
                  </div>
                </div>
              </template>
              <template v-else>
                <span class="md-caption md-success viz-u-display__show">{{ mFile }}</span>
              </template>
            </div>
          </template>

          <!-- The frequency a sweep was measured at, or the one a master
               curve's temperature view is drawn at. -->
          <div class="u_display-flex u--layout-flex-column grid_gap-smaller utility-margin-top">
            <label for="sweepFrequencyC" class="md-body-2">
              {{
                isFrequencyDomain
                  ? 'Temperature view at (rad/s)'
                  : 'Measurement Frequency (rad/s)'
              }}
              <HelpPopover label="Measurement Frequency">
                <template v-if="isFrequencyDomain">
                  The angular frequency the temperature view is drawn at. It does not change
                  the fit.
                </template>
                <template v-else>
                  The angular frequency of your temperature sweep.
                </template>
                Multiply frequency in Hz by 2π: 1 Hz is 6.2832 rad/s.
              </HelpPopover>
            </label>
            <input
              v-model.number="sweepFrequency"
              class="form__input form__input--flat form__input--half"
              type="number"
              name="sweepFrequency"
              id="sweepFrequencyC"
              min="0"
              step="any"
            />
          </div>

          <!-- The section's own apply button: every widget above is inert
               until it is hit, so it lives with them rather than carrying a
               bespoke visibility state at the panel's foot. -->
          <div class="u_display-flex u_centralize_content utility-margin-top">
            <a
              class="btn-text btn--noradius"
              :class="{ disabled: !updateBtn }"
              href="#"
              @click="handleUpdate"
            >
              <span class="md-body-1">Update</span>
            </a>
          </div>
        </template>
      </template>
    </div>

    <!-- Shift file name display -->
    <div v-if="mFile" class="md-alert md-alert--info utility-margin-top">
      <md-icon class="md-alert-icon u--color-primary u_margin-right-small">info</md-icon>
      <span class="md-alert-content">
        <strong>Shift File:</strong> {{ reduceDescription(mFile, 15, true) }}
      </span>
    </div>

  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue';
import { useStore } from 'vuex';
import { useOptionalChaining } from '@/composables';
import { useReduce } from '@/composables/useReduce';
import {
  fractionToPercent,
  percentToFraction,
  ERROR_SCALE_DEFAULT,
  ERROR_SCALE_STEP,
  PERCENT_INPUT_STEP,
  RELATIVE_ERROR_DEFAULT_PERCENT,
  SMOOTHNESS_DEFAULT,
  SMOOTHNESS_MAX,
  SMOOTHNESS_MIN,
  SMOOTHNESS_STEP,
  SWEEP_FREQUENCY_DEFAULT,
  displayedPronyTerms,
  effectivePronyMax,
  pronyRequestFields,
  pronyTooltipLeft,
  pronyTermsForLoadedFile,
  usablePronyCap,
} from '@/composables/useDynamfitDefaults';
import {
  buildShiftTransformFields,
  defaultShiftSource,
  shiftSourceForDomain,
  shiftSourcesFor,
  ShiftDomain,
  ShiftSource,
} from '@/composables/useDynamfitShiftSource';
import Pagination from '@/components/explorer/Pagination.vue';
import HelpPopover from '@/components/HelpPopover.vue';

defineOptions({
  name: 'ChartSetting',
});

interface XmlItem {
  id: string;
  title: string;
  contains: Array<{
    property: string;
    table: string;
  }>;
}

interface SearchResults {
  xmls?: XmlItem[];
  counts?: number;
}

interface SelectedItemProperty {
  property: string;
  table: string;
  index: number;
}

const { optionalChaining } = useOptionalChaining();
const { reduceDescription } = useReduce();
const store = useStore();

// Reactive state
const showToolTip = ref(false);
const isTemp = ref(true);
const useSample = ref(false);
const selectedProperty = ref('frequency');
const limit = ref(2);
const results = ref<SearchResults>({});
const currentItem = ref<XmlItem | null>(null);
const selectedItemProperty = ref<SelectedItemProperty | null>(null);
const currentPage = ref(1);
const totalPages = ref(0);
const dataType = ref<string | undefined>(undefined);
const ttsp = ref(false);
const transformMethod = ref<ShiftSource | ''>('');
const referenceTemperature = ref<string | number | null>(null);
const referenceEstimated = ref(false);
// Open on arrival: the source buttons are the first thing the user needs, and
// nothing collapses them again except an explicit click on the header caret.
const cDataSourceOpen = ref(true);
const cFormatOpen = ref(false);
// Held as the values the API takes; the relative-error input binds to the
// percent proxy below so the units on screen match its label. The boxes start at the real
// defaults (no placeholder: the spinner steps from the box's value, and a
// placeholder made it step from '' → 0.1 instead of from 1 → 1.1). A cleared
// box is '' (what v-model.number yields for an emptied number input) and
// stands for the default; the payload substitutes it at send time.
type Blankable = number | '';
const smoothness = ref<Blankable>(SMOOTHNESS_DEFAULT);
const relativeError = ref<Blankable>(percentToFraction(RELATIVE_ERROR_DEFAULT_PERCENT));
// The widget's other mode: a plain multiplier on the file's own error
// columns. Both values ride in every request and the server consumes
// whichever matches the upload's shape, so neither mode can corrupt the
// other — see the error_scale comment in services routes.py.
const errorScale = ref<Blankable>(ERROR_SCALE_DEFAULT);
const sweepFrequency = ref<Blankable>(SWEEP_FREQUENCY_DEFAULT);

/** The value a blank box stands for; what actually travels to the server. */
const orDefault = (v: Blankable, fallback: number): number =>
  typeof v === 'number' && Number.isFinite(v) ? v : fallback;

const relativeErrorPercent = computed<Blankable>({
  get: () => (relativeError.value === '' ? '' : fractionToPercent(relativeError.value)),
  set: (v) => {
    relativeError.value = v === '' ? '' : percentToFraction(v);
  },
});
const sentRequest = ref(false);
const updateBtn = ref(false);
const cTtspApplied = ref(false);
const cShiftSourceOpen = ref(true);
const selectedPolymerFile = ref('');

const allPolymerFiles = [
  {
    path: '/docs/dynamfit/agilus30-20C_mastercurve.tsv',
    label: 'Agilus30 (20°C)',
    domain: 'frequency',
  },
  {
    path: '/docs/dynamfit/dgeba-ipda-wide-bar-170C_mastercurve.tsv',
    label: 'DGEBA-IPDA (170°C)',
    domain: 'frequency',
  },
  {
    path: '/docs/dynamfit/PETMP-TATATO-OLD-wide-bar-55C_mastercurve.tsv',
    label: 'PETMP-TATATO (55°C)',
    domain: 'frequency',
  },
  {
    path: '/docs/dynamfit/VeroCyan-80C_mastercurve.tsv',
    label: 'VeroCyan (80°C)',
    domain: 'frequency',
  },
  {
    path: '/docs/dynamfit/Cavaille-PS-98k-master-93C.csv',
    label: 'Polystyrene 98kDa, shear (93°C)',
    domain: 'frequency',
  },
  {
    path: '/docs/dynamfit/PMMA-R09-master-clean-148C.csv',
    label: 'PMMA R09 (148°C)',
    domain: 'frequency',
  },
  {
    path: '/docs/dynamfit/fisher-polycarbonate-150C_mastercurve.csv',
    label: 'Polycarbonate (150°C)',
    domain: 'frequency',
  },
  {
    path: '/docs/dynamfit/agilus30-1Hz_temp.tsv',
    label: 'Agilus30 (1Hz)',
    domain: 'temperature',
  },
  {
    path: '/docs/dynamfit/dgeba-ipda-wide-bar-1Hz_temp.tsv',
    label: 'DGEBA-IPDA (1Hz)',
    domain: 'temperature',
  },
  {
    path: '/docs/dynamfit/PETMP-TATATO-OLD-wide-bar-1Hz_temp.tsv',
    label: 'PETMP-TATATO (1Hz)',
    domain: 'temperature',
  },
  {
    path: '/docs/dynamfit/VeroCyan-1Hz_temp.tsv',
    label: 'VeroCyan (1Hz)',
    domain: 'temperature',
  },
  {
    path: '/docs/dynamfit/PMMA-R09-1Hz_temp-sweep-clean.csv',
    label: 'PMMA R09 (1Hz)',
    domain: 'temperature',
  },
];

const popularPolymerFiles = computed(() =>
  allPolymerFiles.filter((f) => f.domain === selectedProperty.value)
);
const skipTtspWatchers = ref(false);
// Held for the whole of resetAll() and released only after Vue has flushed the
// watcher queue. Every watcher that can start a fit checks it, so tearing the
// session down never fires a request against the file we just deleted.
const resetting = ref(false);
// Counts the times the ω-T setup was cleared (Reset, unticking, new data). An
// answer to a request sent before the latest clearing leaves the panel alone.
let ttspClearings = 0;

// Computed
const token = computed(() => store.getters['auth/token']);
const dynamfit = computed(() => store.getters['explorer/dynamfit']);
const mFile = computed(() => store.getters['explorer/getDynamfitManualFile']);

const disableInput = computed(() => {
  return !dynamfitData.value || !Object.keys(dynamfitData.value).length;
});

const dynamfitData = computed(() => {
  return store.getters['explorer/getDynamfitData'];
});

// The server's term cap for the extracted data; null on the temperature
// preview or before the first response.
const cServerMaxProny = computed(() => usablePronyCap(dynamfitData.value?.max_prony));
const cPronyTerms = computed(() =>
  displayedPronyTerms(dynamfit.value.range, dynamfitData.value?.number_of_prony)
);
const cPronyMax = computed(() => effectivePronyMax(cServerMaxProny.value, cPronyTerms.value));
// The value under the thumb while it is being dragged, null otherwise. It is
// local, so the label and tooltip follow the drag without a write into
// dynamfit, which would refit on every step.
const pronyDrag = ref<number | null>(null);
const cPronyShown = computed(() => pronyDrag.value ?? cPronyTerms.value);
const cPronyTooltipLeft = computed(() => pronyTooltipLeft(cPronyShown.value, cPronyMax.value));
// A release that ends where the drag began fires no change event, so the drag
// also ends on the pointer's release, wherever that lands. Deferred a task so
// the change event of the same release still reads the dragged value.
const endPronyDrag = (): void => {
  setTimeout(() => {
    pronyDrag.value = null;
  }, 0);
};
const onPronyTermsInput = (event: Event): void => {
  if (pronyDrag.value === null) {
    window.addEventListener('pointerup', endPronyDrag, { once: true });
  }
  pronyDrag.value = Number((event.target as HTMLInputElement).value);
};
// The user's move of the slider sets the grid size, one write on change.
const onPronyTermsChange = (event: Event): void => {
  dynamfit.value.range = Number((event.target as HTMLInputElement).value);
  pronyDrag.value = null;
};

const cAxisLabel = computed(() =>
  selectedProperty.value === 'temperature' ? 'Temperature (°C)' : 'Frequency (rad/s)'
);

const isFrequencyDomain = computed(() => selectedProperty.value === 'frequency');

const cShiftSources = computed(() => shiftSourcesFor(selectedProperty.value as ShiftDomain));

// Error columns are only known WITH the fit response: upload-data echoes every
// column upload_init produced, keyed by name. Before the first response
// dynamfitData is {}, so disableInput already ghosts the error widget; both
// flags flip on the same commit. This drives which MODE the widget renders in
// (Relative Error % vs Error Scale), not whether it is enabled. Known stale
// window: loadPolymerFile() swaps the file without clearing dynamfitData, so
// this can read wrong for one request after replacing a 5-column file with a
// 3-column one — harmless, because every request carries both mode's values
// and the server consumes the one matching the upload's actual shape.
// Clearing first would flip disableInput mid-request and collapse the whole
// panel, which is worse than a briefly stale label.
const cHasErrorColumns = computed<boolean>(() => {
  const rows = dynamfitData.value?.['upload-data'];
  if (!Array.isArray(rows) || !rows.length) return false;
  const cols = Object.keys(rows[0] ?? {});
  return (
    cols.includes('Error') ||
    (cols.includes('G Storage Error') && cols.includes('G Loss Error'))
  );
});

const updateControls = computed(() => {
  return !!dynamfit.value?.fileUpload || !!results.value?.xmls?.length;
});

const isBT = computed(() => {
  return ttsp.value && transformMethod.value === 'BT';
});

const isShiftFile = computed(() => {
  return ttsp.value && transformMethod.value === 'manual';
});

// Methods
const resetAll = async (): Promise<void> => {
  resetting.value = true;
  ttspClearings++;

  // Unconditionally, not just when a file exists: the toast we most need to
  // clear is the one raised by a failed fit that never produced a file.
  store.commit('resetSnackbar');

  await resetChart();

  selectedProperty.value = 'frequency';
  currentItem.value = null;
  selectedItemProperty.value = null;
  currentPage.value = 1;
  totalPages.value = 0;
  results.value = {};
  limit.value = 2;
  dataType.value = undefined;
  transformMethod.value = '';
  ttsp.value = false;
  smoothness.value = SMOOTHNESS_DEFAULT;
  relativeError.value = percentToFraction(RELATIVE_ERROR_DEFAULT_PERCENT);
  errorScale.value = ERROR_SCALE_DEFAULT;
  store.commit('explorer/setDynamfitManualFile', '');
  cTtspApplied.value = false;
  cShiftSourceOpen.value = true;
  cFormatOpen.value = false;
  selectedPolymerFile.value = '';
  useSample.value = false;
  updateBtn.value = false;
  sentRequest.value = false;
  showToolTip.value = false;
  skipTtspWatchers.value = false;
  referenceTemperature.value = null;
  referenceEstimated.value = false;
  sweepFrequency.value = SWEEP_FREQUENCY_DEFAULT;
  store.commit('explorer/setDynamfitSourceType', '');
  // Start state: the four source buttons, per the panel's default.
  cDataSourceOpen.value = true;

  // Load-bearing: Vue flushes watcher callbacks asynchronously, so releasing
  // the flag synchronously would let every guarded watcher run anyway.
  await nextTick();
  resetting.value = false;
};

const downloadTitle = (): string => {
  const axis = selectedProperty.value === 'temperature' ? 'temperature (°C)' : 'frequency (rad/s)';
  return (
    `An example tsv file of 3 columns: ${axis}, G' (Pa), G" (Pa).`
  );
};

// Must be called in the SAME synchronous block as the `fileUpload` write: the
// deep watcher on `dynamfit` triggers the fit, and Vue batches watcher
// callbacks per flush, so two writes in one tick cost exactly one request.
const applyDefaultPronyTerms = (fileText: string): void => {
  // A temperature file has no frequency axis until the ω-T transform has run,
  // so its grid size starts unset: the server sizes each fit from the span
  // and the slider shows the size reported. A frequency file gets 3 terms per
  // decade of its span (unset when it has no readable span).
  dynamfit.value.range = pronyTermsForLoadedFile(fileText, selectedProperty.value);
};

// Clear everything inside the ω-T segment — source, reference temperature,
// estimate flag, measurement frequency, shift file — without touching the
// checkbox itself. skipTtspWatchers marks the writes as programmatic, keeping
// the ω-T checkbox, reference-temperature, estimate and frequency watchers
// from arming the Update link or refitting over a reset.
const resetTtspSegment = (): void => {
  ttspClearings++;
  skipTtspWatchers.value = true;
  transformMethod.value = '';
  referenceTemperature.value = null;
  referenceEstimated.value = false;
  sweepFrequency.value = SWEEP_FREQUENCY_DEFAULT;
  cTtspApplied.value = false;
  cShiftSourceOpen.value = true;
  store.commit('explorer/setDynamfitManualFile', '');
  // Release only after the watcher queue for this batch has flushed.
  nextTick(() => {
    skipTtspWatchers.value = false;
  });
};

// Fresh data must not inherit the previous dataset's ω-T setup: the deep
// dynamfit watcher refits as soon as fileUpload is written, and any transform
// still armed here would be applied to the new file silently. Call this in
// the same synchronous block as the load so the reset and the file write land
// in one watcher flush.
const resetTtspForNewData = (): void => {
  skipTtspWatchers.value = true;
  ttsp.value = false;
  resetTtspSegment();
};

const onInputChange = async (e: Event): Promise<void> => {
  useSample.value = false;
  displayInfo('Uploading File...');
  const target = e.target as HTMLInputElement;
  const file = [...(target?.files || [])];
  const allowedTypes = ['csv', 'tsv', 'tab-separated-values', 'plain'];
  try {
    const extension = file[0]?.type?.replace(/(.*)\//, '') || file[0]?.name.split('.').pop();
    if (!extension || !allowedTypes.includes(extension)) {
      return displayInfo('Unsupported file format');
    }
    // The upload response only carries the mangled server name, so remember
    // what the user actually picked before dispatching.
    const originalName = file[0]?.name ?? '';
    const fileText = await file[0].text();
    const { fileName } = await store.dispatch('uploadFile', {
      file,
      isTemp: isTemp.value,
    });
    if (fileName) {
      resetTtspForNewData();
      applyDefaultPronyTerms(fileText);
      dynamfit.value.fileUpload = fileName;
      store.commit('explorer/setDynamfitSourceType', 'upload');
      store.commit('explorer/setDynamfitFileMeta', { label: '', originalName });
      displayInfo('Upload Successful', 1500);
    }
  } catch (err) {
    const error = err as Error;
    store.commit('setSnackbar', {
      message: error?.message || 'Something went wrong',
      action: () => onInputChange(e),
    });
  }
};

const onShiftFileChange = async (e: Event): Promise<void> => {
  displayInfo('Uploading Shift File...');
  store.commit('explorer/setDynamfitManualFile', '');
  const target = e.target as HTMLInputElement;
  const file = [...(target?.files || [])];
  const allowedTypes = ['csv', 'tsv', 'tab-separated-values', 'plain'];
  try {
    const extension = file[0]?.type?.replace(/(.*)\//, '') || file[0]?.name.split('.').pop();
    if (!extension || !allowedTypes.includes(extension)) {
      return displayInfo('Unsupported file format');
    }
    const { fileName } = await store.dispatch('uploadFile', {
      file,
      isTemp: isTemp.value,
    });
    if (fileName) {
      store.commit('explorer/setDynamfitManualFile', fileName);
      displayInfo('Shift file uploaded', 1500);
      updateBtn.value = true;
    }
  } catch (err) {
    const error = err as Error;
    store.commit('setSnackbar', {
      message: error?.message || 'Something went wrong',
      action: () => onShiftFileChange(e),
    });
  }
};

const resetChart = async (): Promise<void> => {
  const name = dynamfit.value.fileUpload || selectedItemProperty.value?.index;
  if (!name) return;

  store.commit('resetSnackbar');

  // Clear the client state whether or not the delete succeeded. Leaving the
  // store half-populated after a failed DELETE strands the user in a session
  // they cannot reset; orphaning a server-side temp file is the cheaper cost.
  if (!useSample.value) {
    await store.dispatch('deleteFile', {
      name,
      isTemp: isTemp.value,
    });
  }
  clearDynamfitData();
};

const displayInfo = (msg: string, duration?: number): void => {
  if (msg) {
    store.commit('setSnackbar', {
      message: msg,
      duration: duration ?? 3000,
    });
  }
};

const clearDynamfitData = (): void => {
  useSample.value = false;
  store.commit('explorer/resetDynamfit');
  store.commit('explorer/resetDynamfitData');
  store.commit('explorer/setDynamfitManualFile', '');
};

// `fromUpdate` says the user hit the Update button, as opposed to one of the
// watchers below repainting after a prony/smoothness/file change. Only that
// click is allowed to move the visualizer to the cross-domain tab: a repaint
// that happens to carry the already-applied transform should leave the user on
// whatever tab they were reading.
const updateChart = async (fromUpdate = false): Promise<void> => {
  // Belt and braces: the watchers below already guard, but this also covers the
  // handleSelect() shortcut just underneath.
  if (resetting.value) return;

  if ((selectedItemProperty.value?.index ?? -1) >= 0) {
    return await handleSelect();
  }

  const payload: Record<string, unknown> = {
    useSample: useSample.value,
    file_name: dynamfit.value.fileUpload,
    ...pronyRequestFields(dynamfit.value.range),
    model: dynamfit.value.model,
    domain: selectedProperty.value,
    smoothness: orDefault(smoothness.value, SMOOTHNESS_DEFAULT),
    relative_error: orDefault(relativeError.value, percentToFraction(RELATIVE_ERROR_DEFAULT_PERCENT)),
    error_scale: orDefault(errorScale.value, ERROR_SCALE_DEFAULT),
    // Say "no transform" out loud rather than leaving the key off. The
    // shift-factor source below overwrites this when ω-T is checked; unchecked, it keeps
    // the server from inferring a transform and returning a temperature
    // curve the user never asked for.
    transform_method: 'none',
  };

  if (ttsp.value && transformMethod.value) {
    // Booij–Thoone, or the uploaded table driving the transform; without a
    // table the file source sends 'none'.
    Object.assign(
      payload,
      buildShiftTransformFields({
        domain: selectedProperty.value as ShiftDomain,
        source: transformMethod.value,
        reference: referenceTemperature.value,
        referenceEstimated: referenceEstimated.value,
        shiftFile: mFile.value,
        sweepFrequency: sweepFrequency.value,
      })
    );
  }

  store.commit('explorer/setDynamfitDomain', selectedProperty.value);
  const clearings = ttspClearings;
  const arrived = await store.dispatch('explorer/fetchDynamfitData', {
    ...payload,
    retry: () => updateChart(fromUpdate),
  });
  if (clearings !== ttspClearings) return;
  if (!arrived) {
    // The section stays as the user left it, ready for another Update.
    if (ttsp.value) updateBtn.value = true;
    return;
  }
  updateBtn.value = false;
  // Gate on what was actually SENT, not on transformMethod being set: with the
  // box unchecked the payload says 'none', and treating that as "applied" used
  // to collapse the config and (in the temperature domain) reveal fit controls
  // for a fit that doesn't exist.
  const transformSent = payload.transform_method !== 'none';
  if (selectedProperty.value === 'temperature') cTtspApplied.value = transformSent;
  if (transformSent) {
    if (fromUpdate) store.commit('explorer/triggerDynamfitTransformTab');
    cShiftSourceOpen.value = false;
    nextTick(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
  }
};

const handleUpdate = async (): Promise<void> => {
  // The link is always rendered inside the Shift Factors section now;
  // the disabled class ghosts it, this guard makes the state real.
  if (!updateBtn.value) return;
  updateBtn.value = false;
  await updateChart(true);
};

const goBack = (): void => {
  currentItem.value = null;
  selectedItemProperty.value = null;
};

const cSelectSource = (type: string): void => {
  if (type === 'surprise') {
    loadSurpriseFile();
    return;
  }
  dataType.value = type;
};

const cGoBackToMain = (): void => {
  dataType.value = undefined;
  selectedPolymerFile.value = '';
};

const loadPolymerFile = async (filePath: string, sourceType: string): Promise<void> => {
  displayInfo('Loading polymer data...');
  try {
    const response = await fetch(filePath);
    if (!response.ok) throw new Error('Failed to fetch file');
    const blob = await response.blob();
    const fileText = await blob.text();
    const fileName = filePath.split('/').pop() || 'polymer_data.txt';
    const file = new File([blob], fileName, { type: blob.type || 'text/plain' });
    const { fileName: uploadedName } = await store.dispatch('uploadFile', {
      file: [file],
      isTemp: isTemp.value,
    });
    if (uploadedName) {
      resetTtspForNewData();
      applyDefaultPronyTerms(fileText);
      dynamfit.value.fileUpload = uploadedName;
      store.commit('explorer/setDynamfitSourceType', sourceType);
      store.commit('explorer/setDynamfitFileMeta', {
        label: allPolymerFiles.find((f) => f.path === filePath)?.label ?? '',
        originalName: fileName,
      });
      displayInfo('File loaded successfully', 1500);
    }
  } catch (err) {
    const error = err as Error;
    store.commit('setSnackbar', {
      message: error?.message || 'Failed to load polymer file',
      action: () => loadPolymerFile(filePath, sourceType),
    });
  }
};

const loadPopularPolymer = async (): Promise<void> => {
  if (!selectedPolymerFile.value) return;
  await loadPolymerFile(selectedPolymerFile.value, 'popular');
};

const loadSurpriseFile = async (): Promise<void> => {
  const files = popularPolymerFiles.value;
  if (!files.length) return;
  const currentFile = dynamfit.value?.fileUpload || '';
  let candidates = files.filter((f) => f.path.split('/').pop() !== currentFile);
  if (!candidates.length) candidates = files;
  const pick = candidates[Math.floor(Math.random() * candidates.length)];
  await loadPolymerFile(pick.path, 'surprise');
};

const handleSelect = async (): Promise<void> => {
  if (sentRequest.value) {
    store.commit('setSnackbar', { message: 'Please wait & try after a few sec' });
    return;
  }

  if (!selectedItemProperty.value) {
    store.commit('setSnackbar', {
      message: 'Please select an item before proceeding.',
      type: 'error',
      duration: 4000,
    });
    return;
  }

  sentRequest.value = true;
  try {
    const payload = {
      id: currentItem.value?.id,
      domain: selectedProperty.value,
      index: selectedItemProperty.value.index,
      numberOfProny: cPronyTerms.value,
      model: dynamfit.value.model,
    };

    const response = await fetch('/api/mn/loadxml', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token.value,
      },
      body: JSON.stringify(payload),
    });
    const resp = await response.json();
    if (!response.ok) {
      sentRequest.value = false;
      throw new Error(resp.message);
    }

    const data = resp?.response ?? {};
    resetTtspForNewData();
    store.commit('explorer/setDynamfitDomain', selectedProperty.value);
    store.commit('explorer/setDynamfitFileMeta', {
      label: currentItem.value?.title ?? '',
      originalName: '',
    });
    store.commit('explorer/setDynamfitData', data);
    sentRequest.value = false;
  } catch (err) {
    sentRequest.value = false;
    const error = err as Error;
    store.commit('setSnackbar', {
      message: error.message || 'Something went wrong. Please try again.',
      type: 'error',
      duration: 1000,
    });
  }
};

const search = async (): Promise<void> => {
  const payload = {
    has: selectedProperty.value,
    limit: limit.value || 2,
    page: currentPage.value,
  };
  try {
    const response = await fetch('/api/xml/xml-has-property', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token.value,
      },
      body: JSON.stringify(payload),
    });

    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.message);
    }
    results.value = data;
    totalPages.value = Math.ceil(data.counts / limit.value);
  } catch (err) {
    const error = err as Error;
    store.commit('setSnackbar', {
      message: error.message || 'Something went wrong. Please try again.',
      type: 'error',
      duration: 10000,
    });
  }
};

const goToPage = async (page: number): Promise<void> => {
  if (page < 1 || page > totalPages.value) return;
  currentPage.value = page;
  await search();
};

// Watchers
watch(transformMethod, (newValue) => {
  store.commit(
    'explorer/setDynamfitTransformMethod',
    (newValue || 'none') as 'none' | 'BT' | 'manual'
  );
  if (newValue) updateBtn.value = true;
});

watch(
  dynamfit,
  (newVal) => {
    if (resetting.value) return;
    if (!newVal) return;
    updateChart();
  },
  { deep: true }
);

watch([smoothness, relativeError, errorScale], () => {
  if (resetting.value) return;
  // A blank box is a real setting (the default), so it refits like any other.
  updateChart();
});

watch(limit, () => {
  if (resetting.value) return;
  return search();
});

watch(selectedProperty, (v) => {
  if (v !== 'select') {
    cDataSourceOpen.value = true;
    cTtspApplied.value = false;
    cShiftSourceOpen.value = true;
    // Keep the chosen source where the new domain offers it; Booij–Thoone
    // needs a temperature sweep, so a master curve falls back to the file.
    if (ttsp.value && transformMethod.value) {
      transformMethod.value = shiftSourceForDomain(transformMethod.value, v as ShiftDomain);
    }
  }
});

watch(
  () => dynamfit.value?.fileUpload,
  (newVal, oldVal) => {
    // Reset must land on the source grid, not the upload sub-panel. The guard
    // leaves the intended "Change file" behaviour alone — confirmChangeFile in
    // DynamFit.vue never sets this flag.
    if (resetting.value) return;
    if (oldVal && !newVal) {
      dataType.value = 'upload';
      cDataSourceOpen.value = true;
      nextTick(() => {
        document
          .getElementById('C_Viscoelastic_Data')
          ?.closest('.dynamfit-shift-upload')
          ?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      });
    }
  }
);

// Checking ω-T selects the domain's default source and arms Update; nothing is sent until the
// button is hit. UNCHECKING acts immediately: it abandons the transform
// outright — segment reset (otherwise the hidden source would silently revive
// on the next check) and a repaint without the transform, emptying the
// figures that only the transform filled. Update applies config; withdrawing
// it should not need a second click. Programmatic writes (data-load reset,
// session reset) come flagged and stay silent.
watch(ttsp, (checked) => {
  if (resetting.value || skipTtspWatchers.value) return;
  if (!checked) {
    resetTtspSegment();
    if (dynamfit.value?.fileUpload) updateChart();
    return;
  }
  transformMethod.value = defaultShiftSource(selectedProperty.value as ShiftDomain);
  updateBtn.value = true;
});

watch(referenceEstimated, (cv, ov) => {
  if (cv) referenceTemperature.value = null;
  if (!skipTtspWatchers.value && cv !== ov) updateBtn.value = true;
});

watch(referenceTemperature, (v) => {
  if (v !== null && v !== '') referenceEstimated.value = false;
  if (resetting.value || skipTtspWatchers.value) return;
  if (!ttsp.value) return;
  updateBtn.value = true;
});

watch(sweepFrequency, () => {
  if (resetting.value || skipTtspWatchers.value) return;
  if (!ttsp.value) return;
  updateBtn.value = true;
});

// A freshly uploaded shift file is likewise inert (onShiftFileChange arms
// Update); the extract runs when the user hits the button. Only the
// no-data hint fires here, since Update could not do anything yet.
watch(mFile, (newFile) => {
  if (!newFile) return;
  if (!ttsp.value) return;
  if (resetting.value) return;
  if (!dynamfit.value?.fileUpload) {
    displayInfo('Shift file loaded. Select or upload a data file to fit and see charts.', 5000);
  }
});

watch(
  () => store.state.explorer.dynamfitSurpriseRequest,
  () => {
    loadSurpriseFile();
  }
);
</script>
