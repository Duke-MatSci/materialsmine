import mutations from './mutations';
import actions from './actions';
import getters from './getters';
import { ExplorerState } from './types';

import gallery from './gallery';
import results from './results';
import curation from './curation';
import sddDatasets from './sddDatasets';

export default {
  namespaced: true,
  modules: {
    gallery,
    results,
    curation,
    sddDatasets,
  },
  state(): ExplorerState {
    return {
      toggleMenuVisibility: false,
      enableAutosuggest: true,
      resultsTab: 'getArticles',
      searchKeyword: '',
      searching: false,
      facetFilterMaterials: [],
      selectedFacetFilterMaterialsValue: null,
      selectedFacetFilterMaterials: {},
      dataset: null,
      datasetThumbnail: '',
      dynamfitDomain: 'frequency',
      dynamfitData: {},
      dynamfitTransformMethod: 'none',
      dynamfitManualFile: '',
      dynamfitSourceType: '',
      dynamfitFileMeta: {
        label: '',
        originalName: '',
      },
      dynamfitSurpriseRequest: 0,
      dynamfitSddProgress: null,
      dynamfitTransformTabRequest: 0,
      dynamfitResetCount: 0,
      dynamfit: {
        range: null,
        fitSettings: false,
        model: 'Linear',
        fileUpload: '',
      },
    };
  },
  mutations,
  actions,
  getters,
};
