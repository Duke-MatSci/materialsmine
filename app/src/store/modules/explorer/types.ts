export interface ExplorerState {
  toggleMenuVisibility: boolean;
  enableAutosuggest: boolean;
  resultsTab: string;
  searchKeyword: string;
  searching: boolean;
  facetFilterMaterials: any[];
  selectedFacetFilterMaterialsValue: string | null;
  selectedFacetFilterMaterials: Record<string, any>;
  dataset: any;
  datasetThumbnail: string;
  dynamfitDomain: string;
  dynamfitData: Record<string, any>;
  dynamfitTransformMethod: 'none' | 'BT' | 'manual';
  dynamfitManualFile: string;
  dynamfitSourceType: string;
  // The API only ever echoes the mangled upload name, so the catalog label and
  // the user's own filename are captured client-side at load time.
  dynamfitFileMeta: {
    label: string;
    originalName: string;
  };
  dynamfitSurpriseRequest: number;
  dynamfitSddProgress: { batch: number; total: number } | null;
  // Bumped when an Update click applies an omega-T transform, so the visualizer
  // can jump to the cross-domain tab for that click and only that click.
  dynamfitTransformTabRequest: number;
  // Bumped on every dynamfit reset so in-flight fits can tell they are stale.
  dynamfitResetCount: number;
  dynamfit: {
    // null until the user sets it: requests omit it and the server sizes the grid.
    range: number | null;
    fitSettings: boolean;
    model: string;
    fileUpload: string;
  };
}
