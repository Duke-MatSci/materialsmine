import { querySparql, parseSparql } from '@/modules/sparql';
import queries from '@/modules/queries/sampleQueries';
import router from '@/router';
import { ActionContext } from 'vuex';
import { ExplorerState } from './types';

type Context = ActionContext<ExplorerState, any>;

export default {
  // Todo: (@FE) This function should be deprecated.
  async facetFilterMaterials(context: Context): Promise<void> {
    // const sparqlResponse = await querySparql(queries.facetFilterMaterial())
    // const parsedResponse = parseSparql(sparqlResponse)
    // context.commit('setFacetFilterMaterials', parsedResponse || [])
    const response = await fetch('/api/admin/populate-datasets-properties', {
      method: 'GET',
    });

    if (!response || response.statusText !== 'OK') {
      const error = new Error(response?.statusText || 'Something went wrong!');
      throw error;
    }

    if (response.status === 200) {
      const responseData = await response.json();
      context.commit('setFacetFilterMaterials', responseData?.data || []);
    }
  },
  async searchFacetFilterMaterials(context: Context, payload: string): Promise<void> {
    if (!payload) {
      return;
    }

    context.commit('setSelectedFacetFilterMaterialsValue', payload);
    router.push(`/explorer/filter/property/${payload}`);
    const getCount = await querySparql(
      queries.getSearchFacetFilterMaterialCount(payload.split(' ').join(''))
    );
    const getDefinition = await querySparql(
      queries.getSearchFacetFilterMaterialDefinition(payload.split(' ').join(''))
    );
    const getContent = await querySparql(
      queries.getSearchFacetFilterMaterial(payload.split(' ').join(''))
    );

    const parsedResponseCount = parseSparql(getCount);
    const parsedResponseDefinition = parseSparql(getDefinition);
    const parsedResponseContent = parseSparql(getContent);

    context.commit('setSelectedFacetFilterMaterials', {
      parsedResponseCount,
      parsedResponseDefinition,
      parsedResponseContent,
    });
  },
  async fetchSingleDataset(context: Context, uri: string): Promise<any> {
    if (!uri) {
      return;
    }

    let datasets = context.rootGetters['explorer/sddDatasets/getAllDatasets'];

    if (datasets.length < 9) {
      await context.dispatch('explorer/sddDatasets/loadDatasets', {}, { root: true });
      datasets = context.rootGetters['explorer/sddDatasets/getAllDatasets'];
    }

    const dataset = datasets.find((item: any) => item.identifier === uri);
    context.commit('setCurrentDataset', dataset);
    return dataset;
  },
  async fetchDatasetThumbnail(context: Context, uri: string): Promise<string | undefined> {
    if (!uri) {
      return undefined;
    }
    // const response = await fetch(`/api/knowledge/instance?uri=${uri}`, {
    //   method: 'GET',
    // });

    // if (response?.statusText !== 'OK') {
    //   const snackbar = {
    //     message: response.statusText || 'Something went wrong while fetching thumbnail',
    //     duration: 5000,
    //   };
    //   context.commit('setSnackbar', snackbar, { root: true });
    //   return undefined;
    // }

    // const responseData = await response.json();
    // let accessURL: string | undefined;
    // if (Array.isArray(responseData)) {
    //   accessURL = responseData[0]['http://www.w3.org/ns/dcat#accessURL'];
    //   // Note: Initial sets of SDD curations are missing 'www'
    //   if (!accessURL) {
    //     accessURL = responseData[0]['http://w3.org/ns/dcat#accessURL'];
    //   }
    // } else {
    //   accessURL = responseData['http://www.w3.org/ns/dcat#accessURL'];
    //   // Note: Initial sets of SDD curations are missing 'www'
    //   if (!accessURL) {
    //     accessURL = responseData['http://w3.org/ns/dcat#accessURL'];
    //   }
    // }
    // context.commit('setCurrentDatasetThumbnail', accessURL);
    // return accessURL;
    context.commit('setCurrentDatasetThumbnail', uri);
    return uri;
  },
  async fetchViscoelasticData(
    { commit, dispatch }: Context,
    { base64 = '' }: { base64?: string }
  ): Promise<void> {
    if (!base64) return;

    const uri = '/api/_dash-update-component';
    const body = JSON.stringify({
      output:
        '..upload-table.data...upload-alert.children...upload-alert.color...upload-alert.is_open..',
      outputs: [
        { id: 'upload-table', property: 'data' },
        { id: 'upload-alert', property: 'children' },
        { id: 'upload-alert', property: 'color' },
        { id: 'upload-alert', property: 'is_open' },
      ],
      inputs: [{ id: 'upload-data', property: 'contents', value: base64 }],
      changedPropIds: ['upload-data.contents'],
    });
    try {
      const request = await fetch(uri, {
        headers: { accept: 'application/json' },
        body,
        method: 'POST',
      });
      const response = await request.json();

      if (!response || response.status !== 200) {
        const error = new Error(response?.message || 'Something went wrong!');
        throw error;
      }
      commit('setSnackbar', { message: 'Successful Upload', duration: 3000 }, { root: true });
    } catch (err: any) {
      commit(
        'setSnackbar',
        {
          message: err.message,
          action: () => dispatch('fetchViscoelasticData', { base64 }),
        },
        { root: true }
      );
    }
  },
  async fetchDynamfitData(
    { commit, dispatch, rootGetters, state }: Context,
    payload: any
  ): Promise<void> {
    if (!payload.file_name) return;

    // Reset bumps this counter. A fit that was already in flight when the user
    // hit Reset must not repopulate the charts, nor raise a "file not found"
    // toast for the file it just deleted.
    const gen = state.dynamfitResetCount;
    const url = '/api/mn/tri-ve';
    const token = rootGetters['auth/token'];
    try {
      const req = await fetch(url, {
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
        body: JSON.stringify({ ...payload }),
        method: 'POST',
      });

      const response = (await req?.json()) ?? null;
      if (!response || req.status !== 200) {
        const statusCode = req?.status;
        if (statusCode === 401) {
          dispatch('auth/sessionExpired', null, { root: true });
        }
        const message = statusCode === 500 ? 'Internal Server Error' : response?.message;
        const error: any = new Error(message ?? 'Something went wrong!');
        error.cause = statusCode;
        throw error;
      }

      const data = response?.response ?? {};
      const breach = response?.error ?? null;
      if (breach) {
        const { givenName, surName } = rootGetters['auth/user'];
        const data = {
          fullName: `${givenName} ${surName}`,
          email: response?.systemEmail,
          purpose: 'TICKET',
          message: `Code: ${breach?.code} ${breach?.description}`,
        };
        dispatch('contact/contactUs', data, { root: true });
      }
      if (gen !== state.dynamfitResetCount) return;
      commit('setDynamfitData', data);
      // Server-side cautions that don't fail the request — today, estimated
      // Tg/TL peaks sitting suspiciously close to the data's temperature edge.
      const warnings: string[] = Array.isArray(data?.warnings) ? data.warnings : [];
      if (warnings.length) {
        commit(
          'setSnackbar',
          { message: warnings.join(' '), duration: 8000 },
          { root: true }
        );
      }
    } catch (err: any) {
      if (gen !== state.dynamfitResetCount) return;
      // An expired session already put up its own prompt, with a Log in button
      // that a second snackbar would only overwrite — and retrying with the
      // dead token would just fail again.
      if (err?.cause === 401) return;
      const snackbar: any = { message: err.message, type: 'error' };
      if (err?.cause === 400) {
        snackbar.duration = 3000;
      } else {
        snackbar.action = () => dispatch('fetchDynamfitData', payload);
      }
      commit('setSnackbar', snackbar, { root: true });
    }
  },

  async fetchFitShiftData(
    { commit, rootGetters }: Context,
    payload: {
      shift_file_name: string;
      transform_method: 'WLF' | 'hybrid';
      Tg?: number | null;
      C1?: number | null;
      C2?: number | null;
      Ea?: number | null;
      TC?: number | null;
    }
  ): Promise<Record<string, any>> {
    const url = '/api/mn/fit-shift';
    const token = rootGetters['auth/token'];
    const req = await fetch(url, {
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token,
      },
      body: JSON.stringify(payload),
      method: 'POST',
    });

    const response = await req.json();
    if (!req.ok) {
      throw new Error(response?.message ?? 'Failed to fit shift coefficients');
    }

    commit('setDynamfitShiftCoefficients', {
      C1: response.C1 ?? null,
      C2: response.C2 ?? null,
      Tg: response.Tg ?? null,
      Ea: response.Ea ?? null,
      TC: response.TC ?? null,
      a_T_ref: response.a_T_ref ?? null,
      chi2_reduced: response.chi2_reduced ?? null,
      model: response.transform_method ?? null,
    });

    return response;
  },

  async duplicateXml(
    { commit, rootGetters }: Context,
    payload: { id: string; isNew: boolean }
  ): Promise<{ id: string; isNew: boolean } | undefined> {
    const uri = `/api/curate/duplicate/${payload.id}?isNew=${payload.isNew}`;
    const token = rootGetters['auth/token'];
    try {
      const request = await fetch(uri, {
        method: 'POST',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
      });
      const response = await request.json();
      if (!response || !response._id) {
        const error = new Error('Something went wrong!');
        throw error;
      }
      return { id: response._id, isNew: response.isNew };
    } catch (err: any) {
      commit(
        'setSnackbar',
        {
          message: err.message,
        },
        { root: true }
      );
    }
  },
};
