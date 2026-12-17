import { usablePronyCap } from '@/composables/useDynamfitDefaults';
import { ExplorerState } from './types';

export default {
  setMenuVisible(state: ExplorerState): void {
    state.toggleMenuVisibility = !state.toggleMenuVisibility;
  },
  setResultsTab(state: ExplorerState, payload: string): void {
    state.resultsTab = payload;
  },
  setSearchKeyword(state: ExplorerState, payload: string): void {
    state.searchKeyword = payload;
  },
  setFacetFilterMaterials(state: ExplorerState, payload: any[]): void {
    state.facetFilterMaterials = payload;
  },
  setSelectedFacetFilterMaterials(state: ExplorerState, payload: Record<string, any>): void {
    state.selectedFacetFilterMaterials = payload;
  },
  setSelectedFacetFilterMaterialsValue(state: ExplorerState, payload: string | null): void {
    state.selectedFacetFilterMaterialsValue = payload;
  },
  setSearching(state: ExplorerState, payload?: { set: boolean }): void {
    if (payload) {
      state.searching = payload.set;
      return;
    }

    if (state.searchKeyword && state.searchKeyword.length) {
      state.searching = true;
    }
  },
  setEnableAutosuggest(state: ExplorerState, payload: boolean): void {
    state.enableAutosuggest = payload;
  },
  setCurrentDataset(state: ExplorerState, payload: any): void {
    state.dataset = payload;
  },
  setCurrentDatasetThumbnail(state: ExplorerState, payload: string): void {
    state.datasetThumbnail = payload;
  },
  setDynamfitData(state: ExplorerState, payload: Record<string, any>): void {
    state.dynamfitData = payload;
    // A reported number_of_prony writes nothing here: any write inside
    // dynamfit refits. A grid size the user set above the fit's term cap
    // drops to the cap, so the slider's
    // value and maximum move together and the next fit asks for the cap.
    const cap = usablePronyCap(payload?.max_prony);
    const range = state.dynamfit?.range;
    if (cap !== null && typeof range === 'number' && range > cap) {
      state.dynamfit.range = cap;
    }
  },
  resetDynamfitData(state: ExplorerState): void {
    state.dynamfitData = {};
    // Generation counter: a fit dispatched before this reset must not commit
    // its response (or its error toast) afterwards.
    state.dynamfitResetCount++;
  },
  resetDynamfit(state: ExplorerState): void {
    state.dynamfit = {
      range: null,
      fitSettings: false,
      model: 'Linear',
      fileUpload: '',
    };
    // Every reset path funnels through here, so clearing the display metadata
    // alongside the file name keeps the two from drifting apart.
    state.dynamfitFileMeta = { label: '', originalName: '' };
  },
  setDynamfitDomain(state: ExplorerState, payload: string): void {
    state.dynamfitDomain = payload;
  },
  setDynamfitSourceType(state: ExplorerState, payload: string): void {
    state.dynamfitSourceType = payload;
  },
  setDynamfitFileMeta(state: ExplorerState, payload: ExplorerState['dynamfitFileMeta']): void {
    state.dynamfitFileMeta = {
      label: payload?.label ?? '',
      originalName: payload?.originalName ?? '',
    };
  },
  triggerDynamfitSurprise(state: ExplorerState): void {
    state.dynamfitSurpriseRequest++;
  },
  setDynamfitSddProgress(state: ExplorerState, payload: { batch: number; total: number } | null): void {
    state.dynamfitSddProgress = payload;
  },
  triggerDynamfitTransformTab(state: ExplorerState): void {
    state.dynamfitTransformTabRequest++;
  },
  setDynamfitTransformMethod(
    state: ExplorerState,
    payload: 'none' | 'WLF' | 'hybrid' | 'manual' | 'BT'
  ): void {
    state.dynamfitTransformMethod = payload;
  },
  setDynamfitManualFile(state: ExplorerState, payload: string): void {
    state.dynamfitManualFile = payload;
  },
  setDynamfitShiftCoefficients(
    state: ExplorerState,
    payload: ExplorerState['dynamfitShiftCoefficients']
  ): void {
    state.dynamfitShiftCoefficients = payload;
  },
  resetDynamfitShiftCoefficients(state: ExplorerState): void {
    state.dynamfitShiftCoefficients = {
      C1: null,
      C2: null,
      Tg: null,
      Ea: null,
      TC: null,
      a_T_ref: null,
      chi2_reduced: null,
      model: null,
    };
  },
};
