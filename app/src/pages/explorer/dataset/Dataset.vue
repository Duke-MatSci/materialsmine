<template>
  <div class="image-detail-page">
    <div class="section_loader" v-if="loading">
      <spinner :loading="loading" text="Loading Dataset" />
    </div>
    <div class="utility-roverflow" v-else-if="dataset">
      <div class="utility-content__result teams_partner">
        <div class="utility-space search_box_form u--layout-flex-justify-end">
          <md-button id="navbackBtn" class="md-icon-button" @click.prevent="navBack">
            <md-tooltip> Go Back </md-tooltip>
            <md-icon>arrow_back</md-icon>
          </md-button>
          <md-button
            v-if="isAuth"
            class="md-icon-button"
            @click.prevent="copyDataDictionary(distributions)"
          >
            <md-tooltip> Grab Data Dictionary Link </md-tooltip>
            <md-icon>recycling</md-icon>
          </md-button>
          <md-button id="shareChartBtn" class="md-icon-button" @click.prevent="handleShare">
            <md-tooltip> {{ shareToolTip }} </md-tooltip>
            <md-icon>share</md-icon>
          </md-button>
          <md-button
            v-if="isAuth && isAdmin"
            class="md-icon-button"
            @click.prevent="toggleDialogBox"
          >
            <md-tooltip> Delete Dataset </md-tooltip>
            <md-icon>delete_outline</md-icon>
          </md-button>
          <md-button
            v-if="isAuth && isAdmin"
            class="md-icon-button"
            :disabled="submittingToKG"
            @click.prevent="submitToKnowledgeGraph"
          >
            <md-tooltip> Click to submit dataset to the Knowledge Graph </md-tooltip>
            <md-icon>{{ submittingToKG ? 'hourglass_empty' : 'publish' }}</md-icon>
          </md-button>
          <div v-if="kgProgress" class="u_progress-bar u--margin-leftxs">
            <span>Batch {{ kgProgress.batch }}/{{ kgProgress.total }}</span>
            <div class="u_progress-bar_track">
              <div
                class="u_progress-bar_fill"
                :style="{ width: Math.round((kgProgress.batch / kgProgress.total) * 100) + '%' }"
              ></div>
            </div>
          </div>
          <!-- <div v-if="isAuth && isAdmin">
            <md-button class="md-icon-button" @click.prevent="editDataset">
              <md-tooltip> Edit Dataset </md-tooltip>
              <md-icon>edit</md-icon>
            </md-button>
          </div>
          <div v-if="isAuth && isAdmin">
            <md-button class="md-icon-button" @click.prevent="linkDataset">
              <md-tooltip> Link to SDD </md-tooltip>
              <md-icon>link</md-icon>
            </md-button>
          </div> -->
        </div>
      </div>

      <md-card md-theme="green-card" class="md-primary u--shadow-none u--padding-zero-mobile">
        <md-card-header class="section_md-header">
          <md-card-header-text class="section_text-col flex-item">
            <div v-if="dataset && dataset.label" class="md-title u--margin-header">
              {{ optionalChaining(() => dataset.label) || 'Curated Dataset' }}
            </div>
            <div v-if="dataset && dataset.doi">
              DOI: <span class="u--b-rad">{{ doi }}</span>
            </div>
            <div v-if="dataset && dataset.description">
              {{ dataset.description }}
            </div>
          </md-card-header-text>
          <div
            v-if="dataset && dataset.thumbnail"
            class="quicklinks_content flex-item u--padding-zero"
            style="max-width: 20rem"
          >
            <img
              v-if="thumbnail"
              :src="optionalChaining(() => thumbnail)"
              :alt="`${optionalChaining(() => dataset.label)} image` || 'Dataset Thumbnail'"
              class="facet_viewport img"
            />
          </div>
        </md-card-header>
      </md-card>

      <div
        class="search_box_form image-detail-page-tab u--layout-flex-justify-fs u--margin-centered u--font-emph-smm u--margin-bottommd u--color-grey-sec u--dimension-size-m u--margin-leftsm"
      >
        <div
          @click="nav_to_tab"
          name="ds_active"
          :class="{
            'u--margin-rightmd': true,
            'section_tabb-controller': !tabbed_content.ds_active,
            u_pointer: true,
            'u--padding-rl-xs': true,
          }"
        >
          Distributions
        </div>
        <div
          @click="nav_to_tab"
          name="md_active"
          :class="{
            'u--margin-rightmd': true,
            'section_tabb-controller': !tabbed_content.md_active,
            u_pointer: true,
            'u--padding-rl-xs': true,
          }"
        >
          Metadata
        </div>
        <div
          @click="nav_to_tab"
          name="hs_active"
          :class="{
            'u--margin-rightmd': true,
            'section_tabb-controller': !tabbed_content.hs_active,
            u_pointer: true,
            'u--padding-rl-xs': true,
          }"
        >
          History
        </div>
        <!-- <div
          @click="nav_to_tab"
          name="au_active"
          :class="{
            'u--margin-rightmd': true,
            'section_tabb-controller': !tabbed_content.au_active,
            u_pointer: true,
            'u--padding-rl-xs': true,
          }"
        >
          Authors
        </div> -->
      </div>

      <div>
        <div
          id="distributions"
          :class="{
            search_box_form: true,
            'u--layout-flex-justify-se': true,
            explorer_page_header: true,
            'u--layout-flex-switch': tabbed_content.ds_active,
          }"
        >
          <div class="search_box_form howto_item-header">
            <md-button
              :class="{
                'md-icon-button': true,
                'u--layout-hide': hideAssetNavLeft,
              }"
              @click.prevent="reduceAsset('prev')"
            >
              <md-tooltip> Show Left </md-tooltip>
              <md-icon>arrow_back</md-icon>
            </md-button>

            <div class="section_md-header u_display-flex image-detail-page__relatedImg">
              <md-card
                v-for="(item, index) in visibleDistributions"
                class="md-card-class u--margin-none"
                :key="`card_${startIndex + index}`"
              >
                <a
                  :href="optionalChaining(() => item.downloadLink)"
                  :target="item.isExternal ? '_blank' : '_self'"
                  :rel="item.isExternal ? 'noopener noreferrer' : undefined"
                >
                  <md-card-media-cover md-solid>
                    <md-card-media md-ratio="4:3">
                      <md-icon class="explorer_page-nav-card_icon u_margin-top-small">
                        {{ item.isExternal ? 'open_in_new' : 'description' }}
                      </md-icon>
                    </md-card-media>

                    <md-card-area class="u_gridbg">
                      <md-card-header class="u_show_hide">
                        <span class="md-subheading">
                          <strong>{{
                            optionalChaining(() => item.label) || 'Dataset File'
                          }}</strong>
                        </span>
                        <span class="md-body-1">{{
                          item.isExternal ? 'Opens in new tab' : 'Click to download'
                        }}</span>
                      </md-card-header>
                    </md-card-area>
                  </md-card-media-cover>
                </a>
              </md-card>
            </div>

            <md-button
              id="shareChartBtn"
              :class="{
                'md-icon-button': true,
                'u--layout-hide': hideAssetNavRight,
              }"
              @click.prevent="reduceAsset('next')"
            >
              <md-tooltip> Show Right </md-tooltip>
              <md-icon>arrow_forward</md-icon>
            </md-button>
          </div>
        </div>

        <div
          v-if="dataset"
          id="metadata"
          :class="{
            search_box_form: false,
            'u--layout-flex-justify-se': true,
            explorer_page_header: true,
            'u--layout-flex-switch': tabbed_content.md_active,
            metadata: true,
          }"
        >
          <div class="u--margin-pos" v-if="!!organizations.length">
            <span class="u--font-emph-xl u--color-black">
              Associated Organizations/Institutions:
            </span>
            <span
              v-for="(org, index) in organizations"
              :key="`org_${index}`"
              class="u--color-grey-sec"
            >
              <a v-if="index == 0" :href="optionalChaining(() => org[0].id)" target="_blank">
                {{ optionalChaining(() => org[0].name) }}
              </a>
              <a v-else :href="optionalChaining(() => org[0].id)" target="_blank">
                , {{ optionalChaining(() => org[0].name) }}
              </a>
            </span>
          </div>
          <div class="u--margin-pos" v-if="dataset[datasetFields['datePub']]">
            <span class="u--font-emph-xl u--color-black"> Date Published: </span>
            <span class="u--font-emph-xl u--color-grey-sec">
              {{ optionalChaining(() => dataset[datasetFields['datePub']][0]['@value']) || 'N/A' }}
            </span>
          </div>
          <div v-else-if="!organizations.length">
            <span class="u--font-emph-xl u--color-grey-sec"> N/A </span>
          </div>
        </div>

        <div
          v-if="dataset"
          id="history"
          :class="{
            search_box_form: true,
            'u--layout-flex-justify-se': true,
            explorer_page_header: true,
            'u--layout-flex-switch': tabbed_content.hs_active,
          }"
        >
          <div class="wrapper u_margin-top-med" style="min-width: 90%">
            <TableComponent
              emptyState="No revision history found for this dataset"
              :tableData="changeLogs"
              sortBy="timestamp"
            />
          </div>
        </div>

        <!-- <div
          v-if="dataset"
          id="authors"
          :class="{
            search_box_form: true,
            'u--layout-flex-justify-se': false,
            explorer_page_header: true,
            'u--layout-flex-switch': tabbed_content.au_active,
          }"
        >
          <div class="u--margin-pos" v-if="orcidData">
            <span class="u--font-emph-xl u--color-black"> Contact Point: </span>
            <span id="microscropy" class="u--font-emph-xl u--color-grey-sec">
              {{
                optionalChaining(() => orcidData['http://schema.org/givenName'][0]['@value']) || ''
              }}
              {{
                optionalChaining(() => orcidData['http://schema.org/familyName'][0]['@value']) || ''
              }}
            </span>
            <div>
              ORCiD:
              <a class="u--b-rad" :href="optionalChaining(() => orcidData['@id'])" target="_blank">
                {{
                  optionalChaining(() => orcidData['@id']) ||
                  optionalChaining(() => dataset[datasetFields.cp][0]['@id']) ||
                  'N/A'
                }}
              </a>
            </div>
            <div v-if="orcidData['http://www.w3.org/2006/vcard/ns#email']">
              Contact Email:
              {{
                optionalChaining(
                  () => orcidData['http://www.w3.org/2006/vcard/ns#email'][0]['@value']
                ) || 'N/A'
              }}
            </div>
          </div>
          <div class="u--margin-pos" v-else>
            <span class="u--font-emph-xl u--color-grey-sec"> N/A </span>
          </div>
        </div> -->
      </div>
    </div>
    <div v-else class="utility-roverflow u_centralize_text u_margin-top-med">
      <h1 class="visualize_header-h1 u_margin-top-med">Cannot Load Dataset</h1>
    </div>
    <Dialog :active="dialogBoxActive" :min-width="80">
      <template v-slot:title>Delete Dataset?</template>
      <template v-slot:content>
        <md-content v-if="dataset">
          <div>
            This will permanently remove the dataset
            <b>{{ optionalChaining(() => dataset.label) || 'this dataset' }}</b>
          </div>
          and any associated files.
        </md-content>
        <div v-if="dialogLoading">
          <spinner :loading="dialogLoading" text="Deleting Dataset" />
        </div>
      </template>
      <template v-slot:actions>
        <md-button @click.prevent="toggleDialogBox"> No, cancel </md-button>
        <md-button @click.prevent="deleteDataset"> Yes, delete. </md-button>
      </template>
    </Dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, watch, onMounted } from 'vue';

import { useStore } from 'vuex';
import { useRouter } from 'vue-router';
import spinner from '@/components/Spinner.vue';
import TableComponent from '@/components/explorer/TableComponent.vue';
import Dialog from '@/components/Dialog.vue';
import { parseFileName } from '@/modules/whyis-dataset';
import { saveSDDDataset } from '@/modules/kg-utils';
import { useDataDictionary } from '@/composables/useDataDictionary';
import { useFilePagination } from '@/composables/useFilePagination';

defineOptions({
  name: 'DatasetDetailView',
});

interface Props {
  id: string;
}

interface TabbedContent {
  ds_active: boolean;
  md_active: boolean;
  au_active: boolean;
  hs_active: boolean;
}

interface DatasetFields {
  description: string;
  doi: string;
  datePub: string;
  title: string;
  cp: string;
  distribution: string;
  depiction: string;
  organization: string;
}

interface Distribution {
  downloadLink?: string;
  label?: string;
  isExternal?: boolean;
}

interface RorOrganization {
  id?: string;
  name?: string;
}

const props = defineProps<Props>();

const store = useStore();
const router = useRouter();
const { copyDataDictionary } = useDataDictionary();

const isAuth = computed(() => store.getters['auth/isAuthenticated']);
const isAdmin = computed(() => store.getters['auth/isAdmin']);
const dialogBoxActive = computed(() => store.getters.dialogBox);

// Component data
const shareToolTip = ref<string>('Share Dataset');
const tabbed_content = reactive<TabbedContent>({
  ds_active: false,
  md_active: true,
  au_active: true,
  hs_active: true,
});

const datasetFields = reactive<DatasetFields>({
  description: 'http://purl.org/dc/terms/description',
  doi: 'http://purl.org/dc/terms/isReferencedBy',
  datePub: 'http://purl.org/dc/terms/issued',
  title: 'http://purl.org/dc/terms/title',
  cp: 'http://www.w3.org/ns/dcat#contactpoint',
  distribution: 'http://www.w3.org/ns/dcat#distribution',
  depiction: 'http://xmlns.com/foaf/0.1/depiction',
  organization: 'http://xmlns.com/foaf/0.1/Organization',
});

const distributions = ref<Record<string, Distribution>>({});
const allDistributions = computed(() => Object.values(distributions.value));
const {
  startIndex,
  visibleItems: visibleDistributions,
  hideNavLeft: hideAssetNavLeft,
  hideNavRight: hideAssetNavRight,
  navigate: reduceAsset,
  updateNavVisibility,
} = useFilePagination(allDistributions);
const organizations = ref<RorOrganization[][]>([]);
const loading = ref<boolean>(true);
const dialogLoading = ref<boolean>(false);
// const showDeleteConfirm = ref<boolean>(false);
const submittingToKG = ref<boolean>(false);
const kgProgress = computed(() => store.state.explorer.dynamfitSddProgress);

// Computed properties
const dataset = computed(() => store.getters['explorer/getCurrentDataset']);
const thumbnail = computed(() => store.getters['explorer/getDatasetThumbnail']);
const changeLogs = computed(() => store.getters['explorer/curation/getChangeLogs']);
// const routeInfo = computed(() => store.getters.getRouteInfo);

const doi = computed(() => {
  if (dataset.value?.doi) {
    const doiString = dataset.value.doi;
    return doiString.replace('http://dx.doi.org/', '');
  }
  return '';
});

const fullDatasetUri = computed(() => {
  return `${window.location.origin}/explorer/dataset/${props.id}`;
});

// Methods from optional-chaining-util mixin
function optionalChaining(fn: () => any): any {
  try {
    return fn();
  } catch (e) {
    return undefined;
  }
}

// Component methods
const loadDataset = async (): Promise<void> => {
  try {
    await store.dispatch('explorer/fetchSingleDataset', fullDatasetUri.value);
  } catch (e) {
    store.commit('setSnackbar', { message: e });
    loading.value = false;
  }
};

const navBack = (): void => {
  const page = store.getters['explorer/sddDatasets/getPage'] || 1;
  const size = store.getters['explorer/sddDatasets/getPageSize'] || 20;
  router.push({ name: 'DatasetGallery', query: { page, size } });
};

const nav_to_tab = (e: Event): void => {
  Object.keys(tabbed_content).forEach((el) => {
    (tabbed_content as any)[el] = true;
  });
  const target = e.target as HTMLElement;
  const name = target.getAttribute('name');
  if (name) {
    (tabbed_content as any)[name] = false;
  }
};

// const nav_to_doi = (doi: string): void => {
//   router.push(`/explorer/article/${doi}`);
// };

const handleShare = (): void => {
  navigator.clipboard.writeText(fullDatasetUri.value);
  shareToolTip.value = 'Link copied to clipboard';
  setTimeout(() => {
    shareToolTip.value = 'Share Dataset';
  }, 2000);
};

// const editDataset = (): void => {
//   router.push(`/explorer/curate/sdd/edit/${props.id}`);
// };

// const linkDataset = (): void => {
//   router.push(`/explorer/curate/sdd/link/${props.id}`);
// };

const toggleDialogBox = (): void => {
  store.commit('setDialogBox');
};

const deleteDataset = async (): Promise<void> => {
  if (!isAdmin.value || !dataset.value) return;
  dialogLoading.value = true;
  try {
    await store.dispatch('explorer/curation/deleteEntityNanopub', dataset.value.identifier);
    const dist = dataset.value.distribution
      ? Array.isArray(dataset.value.distribution)
        ? dataset.value.distribution
        : [dataset.value.distribution]
      : [];
    if (dist.length) {
      await store.dispatch('explorer/curation/deleteEntityFiles', {
        distribution: dist,
        thumbnail: dataset.value.thumbnail,
      });
    }
    store.commit('setSnackbar', { message: 'Dataset deleted successfully' });
    router.push({ name: 'DatasetGallery' });
  } catch (error: any) {
    store.commit('setSnackbar', {
      message: error?.message ?? 'Failed to delete dataset',
    });
  } finally {
    toggleDialogBox();
    dialogLoading.value = false;
  }
};

const submitToKnowledgeGraph = async (): Promise<void> => {
  if (!isAdmin.value || !dataset.value || submittingToKG.value) return;
  submittingToKG.value = true;
  try {
    const dist = dataset.value.distribution
      ? Array.isArray(dataset.value.distribution)
        ? dataset.value.distribution
        : [dataset.value.distribution]
      : [];
    const fileList = dist.map((url: string) => ({
      status: 'complete',
      uri: url,
      name: parseFileName(url),
    }));

    const imageList = dataset.value.thumbnail
      ? [{ status: 'complete', accessUrl: dataset.value.thumbnail, originalname: parseFileName(dataset.value.thumbnail) }]
      : [];

    const metaData = {
      did: props.id,
      title: dataset.value.label || '',
      description: dataset.value.description || '',
      doi: dataset.value.doi || '',
      datePub: null,
      organizations: (dataset.value.organization || []).map((name: string) => ({ name })),
      contactPoint: {},
    };

    await saveSDDDataset(fileList, imageList, metaData);
    store.commit('setSnackbar', { message: 'Dataset republished to Knowledge Graph successfully' });
  } catch (error: any) {
    store.commit('setSnackbar', {
      message: error?.message ?? 'Failed to republish dataset to Knowledge Graph',
    });
  } finally {
    submittingToKG.value = false;
  }
};

// Watchers
watch(dataset, (newValues, oldValues) => {
  loading.value = false;
  if (!newValues) return;

  if (newValues?.organization) {
    organizations.value = newValues?.organization?.map((name: string, index: number) => [
      {
        name,
        id: index,
      },
    ]);
  }

  if (newValues?.thumbnail) {
    store.dispatch('explorer/fetchDatasetThumbnail', newValues?.thumbnail);
  }

  if (newValues?.distribution) {
    for (const index in newValues.distribution) {
      const downloadLink = newValues.distribution[index];
      const isExternal = !!downloadLink && !downloadLink.includes('/api/files/');
      distributions.value[index] = {
        downloadLink,
        label: parseFileName(downloadLink),
        isExternal,
      };
    }
    updateNavVisibility();
  }
});

// Lifecycle
onMounted(() => {
  loading.value = true;
  loadDataset();
  store.dispatch('explorer/curation/fetchChangeLogs', props.id);

  if (isAuth.value) {
    store.commit('setSnackbar', {
      message: "ℹ️ Click the recycle icon to copy and reuse this dataset's SDD link",
      duration: 15000,
    });
  }
});
</script>
