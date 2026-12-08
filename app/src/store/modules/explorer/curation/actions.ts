import { CREATE_DATASET_ID_MUTATION } from '@/modules/gql/dataset-gql';
import { SEARCH_SPREADSHEETLIST_QUERY } from '@/modules/gql/material-gql';
import router from '@/router';
import apollo from '@/modules/gql/apolloClient';
import { isValidOrcid } from '@/modules/whyis-dataset';
import { ActionContext } from 'vuex';
import { CurationState } from './types';

type Context = ActionContext<CurationState, any>;

export default {
  async createDatasetIdVuex(
    { commit, dispatch }: Context,
    { isBulk = false }: { isBulk?: boolean }
  ): Promise<void> {
    await apollo
      .mutate({
        mutation: CREATE_DATASET_ID_MUTATION,
      })
      .then((result: any) => {
        const datasetId = result.data.createDatasetId.datasetGroupId;
        commit('setDatasetId', datasetId);
        if (isBulk) return;
        router.push({ name: 'CurateSpreadsheet', params: { datasetId } });
      })
      .catch((error: any) => {
        if (error.message.includes('unused datasetId')) {
          const datasetId = error.message.split('-')[1]?.split(' ')[1];
          commit('setDatasetId', datasetId);
          if (isBulk) return;
          router.push({ name: 'CurateSpreadsheet', params: { datasetId } });
        } else {
          // Show error in snackbar and pass current function as callback
          commit(
            'setSnackbar',
            {
              message: error.message,
              action: () => {
                dispatch('createDatasetIdVuex', { isBulk });
              },
            },
            { root: true }
          );
        }
      });
  },

  async createChartInstanceObject(_context: Context, nanopubPayload: any): Promise<any | Error> {
    const chartObject = nanopubPayload?.['@graph']?.['np:hasAssertion']?.['@graph'][0];

    // Return if not able to retrieve chart object
    if (!chartObject) {
      return new Error('Caching error. Chart object is missing');
    }

    // Build chart instance object
    return {
      description: chartObject['http://purl.org/dc/terms/description']?.[0]?.['@value'],
      identifier: chartObject['@id'],
      label: chartObject['http://purl.org/dc/terms/title']?.[0]?.['@value'],
      thumbnail: chartObject['http://xmlns.com/foaf/0.1/depiction']?.['@id'],
      // depiction: chartObject['http://xmlns.com/foaf/0.1/depiction']?.['http://vocab.rpi.edu/whyis/hasContent']
    };
  },

  // async createDatasetInstanceObject(_context: Context, nanopubPayload: any): Promise<any | Error> {
  //   const datasetObject = nanopubPayload?.['@graph']?.['np:hasAssertion']?.['@graph'][0];

  //   // Return if not able to retrieve chart object
  //   if (!datasetObject) {
  //     return new Error('Caching error. Dataset object is missing');
  //   }

  //   // Build chart instance object
  //   return {
  //     description:
  //       datasetObject['http://purl.org/dc/terms/description']?.[0]?.['@value'] ??
  //       datasetObject['http://purl.org/dc/terms/description']?.['@value'],
  //     identifier: datasetObject['@id'],
  //     label:
  //       datasetObject['http://purl.org/dc/terms/title']?.[0]?.['@value'] ??
  //       datasetObject['http://purl.org/dc/terms/title']?.['@value'],
  //     thumbnail:
  //       datasetObject['http://xmlns.com/foaf/0.1/depiction']?.[
  //         'http://www.w3.org/ns/dcat#accessURL'
  //       ],
  //     doi: datasetObject['http://purl.org/dc/terms/isReferencedBy']?.['@value'],
  //     organization: datasetObject['http://xmlns.com/foaf/0.1/Organization']?.map((org: any) => {
  //       return org?.['http://xmlns.com/foaf/0.1/name']?.['@value'];
  //     }),
  //     distribution: datasetObject['http://www.w3.org/ns/dcat#distribution']?.map((dist: any) => {
  //       return dist?.['@id'];
  //     }),
  //   };
  // },

  async deleteEntityNanopub({ rootGetters }: Context, entityUri: string): Promise<any> {
    const id = entityUri.split('/').pop();
    const token = rootGetters['auth/token'];
    const response = await fetch(`/api/curate/dataset/${id}`, {
      method: 'DELETE',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token,
      },
    });
    if (!response.ok) throw new Error('Failed to delete dataset triples');
    return response.json();
  },

  async submitDatasetToKG(
    { rootGetters, commit }: Context,
    payload: {
      id: string;
      label: string;
      description: string;
      doi: string;
      organization: string[];
      distribution: string[];
      thumbnail: string;
    }
  ): Promise<any> {
    const { id, ...body } = payload;
    const token = rootGetters['auth/token'];
    const response = await fetch(`/api/curate/dataset/${id}/submit-kg`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token,
      },
      body: JSON.stringify(body),
    });

    const contentType = response.headers.get('content-type') || '';

    if (contentType.includes('text/event-stream')) {
      const reader = response.body!.getReader();
      const decoder = new TextDecoder();
      let finalPayload: any = null;
      let buffer = '';

      let done = false;
      while (!done) {
        const { done: streamDone, value } = await reader.read();
        done = streamDone;
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          try {
            const event = JSON.parse(line.slice(6));
            if (event.error) {
              const msg = event.failure?.errors?.[0]?.message || event.message || 'Batch processing failed';
              throw new Error(msg);
            }
            if (event.done) {
              finalPayload = event;
            }
            if (event.batch && event.total) {
              commit('explorer/setDynamfitSddProgress', {
                batch: event.batch,
                total: event.total,
              }, { root: true });
            }
          } catch (parseErr: any) {
            if (parseErr.message !== 'Batch processing failed') continue;
            throw parseErr;
          }
        }
      }

      if (!finalPayload) throw new Error('Stream ended without completion event');
      commit('explorer/setDynamfitSddProgress', null, { root: true });
      return finalPayload;
    }

    if (!response.ok) {
      const err = await response.json().catch(() => ({}));
      throw new Error(err?.message || 'Failed to submit dataset to Knowledge Graph');
    }
    return response.json();
  },

  async deleteEntityES(
    { rootGetters }: Context,
    payload: { identifier: string; type: string }
  ): Promise<void> {
    const { identifier, type } = payload;
    const url = '/api/admin/es';
    const token = rootGetters['auth/token'];
    await fetch(url, {
      method: 'DELETE',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token,
      },
      body: JSON.stringify({ doc: identifier, type: type }),
    });
  },

  async cacheNewEntityResponse(
    { commit, dispatch, rootGetters }: Context,
    payload: { identifier: string; resourceNanopub: any; type: string }
  ): Promise<{ response: any; identifier: string } | Error> {
    const { identifier, resourceNanopub, type } = payload;

    const url = '/api/admin/es';
    let resourceInstanceObject;
    if (type === 'charts') {
      resourceInstanceObject = await dispatch('createChartInstanceObject', resourceNanopub);
    } else if (type === 'datasets') {
      resourceInstanceObject = resourceNanopub;
    } else {
      return new Error('Caching error. Type parameter is missing or invalid');
    }

    const token = rootGetters['auth/token'];

    // 1. Check if a chart with same identifier exist in ES and delete
    if (identifier) {
      await dispatch('deleteEntityES', { identifier, type });
    }

    const fetchResponse = await fetch(url, {
      method: 'PUT',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token,
      },
      body: JSON.stringify({ doc: resourceInstanceObject, type }),
    });

    if (fetchResponse.status !== 200) {
      return new Error(fetchResponse.statusText || `Server error, cannot cache ${type} object`);
    }

    const response = await fetchResponse.json();
    return { response, identifier: resourceInstanceObject.identifier };
  },

  async lookupOrcid({ commit }: Context, orcidId: string): Promise<void> {
    const unhyphenated = /^\d{15}(\d|X)$/.test(orcidId);
    unhyphenated &&
      (orcidId = orcidId.replace(/^\(?(\d{4})\)?(\d{4})?(\d{4})?(\d{3}(\d|X))$/, '$1-$2-$3-$4'));

    if (isValidOrcid(orcidId)) {
      try {
        const url = `https://pub.orcid.org/v3.0/${orcidId}/person`;
        const response = await fetch(url, {
          headers: { Accept: 'application/json' },
        });

        if (!response.ok) {
          return commit('setOrcidData', 'invalid');
        }

        const data = await response.json();
        const result = {
          '@id': `http://orcid.org/${orcidId}`,
          firstName: data.name?.['given-names']?.value || '',
          lastName: data.name?.['family-name']?.value || '',
          email: data.emails?.email?.[0]?.email || '',
        };

        if (result.firstName || result.lastName) {
          return commit('setOrcidData', result);
        } else {
          return commit('setOrcidData', 'invalid');
        }
      } catch {
        const snackbar = {
          message: 'Something went wrong while fetching ORCID data',
          duration: 5000,
        };
        return commit('setSnackbar', snackbar, { root: true });
      }
    } else {
      return commit('setOrcidData', 'invalid');
    }
  },

  async lookupDoi({ commit }: Context, inputDoi: string): Promise<void> {
    const url = `/api/knowledge/getdoi/${inputDoi}`;
    const response = await fetch(url, {
      method: 'GET',
    });
    if (!response.ok) {
      const snackbar = {
        message: response.statusText || 'Something went wrong while fetching DOI data',
        duration: 5000,
      };
      return commit('setSnackbar', snackbar, { root: true });
    }
    const responseData = await response.json();
    return commit('setDoiData', responseData);
  },
  async submitBulkXml(
    { commit, dispatch, rootGetters }: Context,
    files: File[]
  ): Promise<Response> {
    const token = rootGetters['auth/token'];
    await dispatch('createDatasetIdVuex', { isBulk: true });
    const url = `${window.location.origin}/api/curate/bulk?dataset=${rootGetters['explorer/curation/datasetId']}`;
    const formData = new FormData();
    files.forEach((file) => formData.append('uploadfile', file));
    const response = await fetch(url, {
      method: 'POST',
      body: formData,
      redirect: 'follow',
      headers: {
        Authorization: 'Bearer ' + token,
      },
    });
    if (response?.statusText !== 'OK') {
      throw new Error(response.statusText || 'Something went wrong while submitting XMLs');
    }
    const result = await response.json();
    commit('setXmlBulkResponse', result);
    return response;
  },
  async fetchXlsList(
    _context: Context,
    payload: { field: string; pageNumber?: number }
  ): Promise<any> {
    if (!payload.field) return;
    const response = await apollo.query({
      query: SEARCH_SPREADSHEETLIST_QUERY,
      variables: {
        input: {
          field: payload.field,
          pageNumber: payload?.pageNumber ?? 1,
          pageSize: 20,
        },
      },
      fetchPolicy: 'no-cache',
    });
    if (!response) {
      const error = new Error('Server error: Unable to access list!');
      throw error;
    }
    const result = response?.data?.getXlsxCurationList || {};
    return result;
  },
  async fetchCurationData(
    { commit, getters, rootGetters }: Context,
    payload: { id: string; isNew?: boolean } | null = null
  ): Promise<void> {
    const url = !payload ? '/api/curate' : `/api/curate/get/${payload.id}?isNew=${payload?.isNew}`;
    const token = rootGetters['auth/token'];
    const curationData = getters?.getCurationFormData ?? {};

    if (Object.keys(curationData).length && !payload) return curationData;

    const fetchResponse = await fetch(url, {
      headers: {
        Accept: 'application/json',
        Authorization: 'Bearer ' + token,
      },
    });

    if (fetchResponse.status !== 200) {
      throw new Error(fetchResponse.statusText || 'Server error, cannot fetch JSON');
    }
    const response = await fetchResponse.json();
    commit('setCurationFormData', response);
  },

  // Curation Form Page Submit Function
  async submitCurationData(
    { state, commit, rootGetters }: Context,
    { xlsxObjectId = null, isNew = true }: { xlsxObjectId?: string | null; isNew?: boolean } = {}
  ): Promise<void> {
    const cId = state.curationFormData.Control_ID ?? state.curationFormData.CONTROL_ID ?? {};

    if (!cId?.cellValue && !xlsxObjectId) {
      throw new Error('Please enter Control_ID before submitting');
    }

    if (Object.keys(state.curationFormError).length) {
      throw new Error('Field Error: Please fill all required fields');
    }

    const data = JSON.parse(JSON.stringify(state.curationFormData));
    // Process all replace nested field
    const replaceNestedRef = state.replaceNestedRef;
    for (let i = 0; i < replaceNestedRef.length; i++) {
      const element = JSON.parse(replaceNestedRef[i]);
      const title = element.shift();
      const lastKey = element.pop();
      const refData = element.reduce(function (o: any, x: string) {
        return typeof o === 'undefined' || o === null ? o : o[x];
      }, data[title]);
      refData[lastKey] = refData[lastKey].values;
    }
    const url = !xlsxObjectId
      ? `/api/curate?isBaseObject=true&dataset=${rootGetters['explorer/curation/datasetId']}`
      : `/api/curate?xlsxObjectId=${xlsxObjectId}&isBaseUpdate=true&isNew=${isNew}`;
    const method = !xlsxObjectId ? 'POST' : 'PUT';
    const successResponse = !xlsxObjectId ? 201 : 200;
    const requestBody = !xlsxObjectId
      ? JSON.stringify({ curatedjsonObject: data })
      : JSON.stringify({ payload: data });

    const token = rootGetters['auth/token'];

    const fetchResponse = await fetch(url, {
      method: method,
      body: requestBody,
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + token,
      },
    });

    if (fetchResponse.status === 409) {
      const response = await fetchResponse.json();
      const message = response?.message ?? 'Duplicate Curation';
      throw new Error(`${fetchResponse?.statusText}: ${message}`);
    }

    if (fetchResponse.status === 400) {
      const response = await fetchResponse.json();
      const errorObj = response?.fieldError ?? {};
      commit('setCurationFormError', errorObj);
      throw new Error('Field Error: Please fill all required fields');
    }

    if (fetchResponse.status !== successResponse) {
      throw new Error(fetchResponse.statusText || 'Server error, cannot fetch JSON');
    }
    if (fetchResponse.status === successResponse) {
      const response = await fetchResponse.json();
      const sampleId = xlsxObjectId ?? response?.sampleID ?? '';
      if (sampleId) {
        router.push({
          name: 'XmlVisualizer',
          params: { id: sampleId },
          query: { isNewCuration: isNew.toString() },
        });
      } else {
        router.push({ name: 'XmlGallery' });
      }
      commit('setCurationFormData', {});
      const snackbar = {
        message: 'Curation Successful',
        duration: 10000,
      };
      return commit('setSnackbar', snackbar, { root: true });
    }
  },
  async createControlId({ rootGetters, dispatch, commit }: Context): Promise<void> {
    const url = '/api/curate/newsampleid';
    const token = rootGetters['auth/token'];

    try {
      await dispatch('createDatasetIdVuex', { isBulk: true });

      const body = JSON.stringify({
        datasetId: rootGetters['explorer/curation/datasetId'],
      });
      const request = await fetch(url, {
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
        body,
        method: 'POST',
      });

      const { controlID } = await request.json();
      commit('setControlID', controlID);
    } catch (error: any) {
      commit(
        'setSnackbar',
        {
          message: error?.message ?? 'Something went wrong fetching Control_ID',
          action: () => dispatch('createControlId'),
        },
        { root: true }
      );
    }
  },
  async deleteCuration(
    { commit, rootGetters, dispatch }: Context,
    payload: { xmlId: string; isNew: boolean }
  ): Promise<void> {
    try {
      if (!payload || !payload?.xmlId) {
        throw new Error('Incorrect query parameters');
      }
      const token = rootGetters['auth/token'];
      const { xmlId, isNew } = payload;

      await dispatch('deleteEntityNanopub', xmlId);

      const fetchResponse = await fetch(`/api/curate?xlsxObjectId=${xmlId}&isNew=${isNew}`, {
        method: 'DELETE',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
      });

      if (fetchResponse.status !== 200) {
        throw new Error(fetchResponse.statusText || 'Server error, Unable to delete curation');
      }
      const response = await fetchResponse.json();
      const snackbar = {
        message: response?.message ?? 'Delete Successful',
        duration: 5000,
      };
      return commit('setSnackbar', snackbar, { root: true });
    } catch (error: any) {
      const snackbar: any = {
        message: error?.message ?? 'Something went wrong',
        action: () =>
          dispatch('deleteCuration', {
            xmlId: payload.xmlId,
            isNew: payload.isNew,
          }),
      };
      if (error.message === 'Incorrect query parameters') {
        snackbar.duration = 4000;
        delete snackbar.action;
      }
      commit('setSnackbar', snackbar, { root: true });
    }
  },
  async searchRor({ commit }: Context, payload: { query?: string; id?: string }): Promise<any> {
    const { query, id } = payload;
    let url: string;
    if (query) url = `/api/knowledge/ror?query=${query}`;
    else if (id) url = `/api/knowledge/ror?id=${id}`;
    else {
      const snackbar = {
        message: 'Missing parameter from ROR search',
        duration: 10000,
      };
      return commit('setSnackbar', snackbar, { root: true });
    }
    const response = await fetch(url, {
      method: 'GET',
    });
    if (!response.ok) {
      const snackbar = {
        message: response.statusText || 'Something went wrong while fetching ROR data',
        duration: 5000,
      };
      return commit('setSnackbar', snackbar, { root: true });
    }
    const responseData = await response.json();
    const normalized = responseData.map((item: any) => ({
      ...item,
      name:
        item.names?.find((n: any) => n.types?.includes('ror_display'))?.value ||
        item.names?.[0]?.value ||
        '',
      country: {
        country_code: item.locations?.[0]?.geonames_details?.country_code || '',
      },
      addresses: [{ city: item.locations?.[0]?.geonames_details?.name || '' }],
    }));
    commit('setRorData', normalized);
    return normalized;
  },

  async approveCuration(
    { commit, rootGetters, dispatch }: Context,
    { xml }: { xml: any }
  ): Promise<void> {
    const isAdmin = rootGetters['auth/isAdmin'];
    const token = rootGetters['auth/token'];
    if (!isAdmin) {
      return commit(
        'setSnackbar',
        {
          message: 'This action is only available to administrator',
          duration: 7000,
        },
        { root: true }
      );
    }
    commit(
      'setSnackbar',
      {
        message: 'Submitting your curation...',
        duration: 2000,
      },
      { root: true }
    );
    try {
      const response = await fetch('/api/curate/publish', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
        body: JSON.stringify({
          xml: `http://localhost/explorer/xmlvisualizer/${xml.id}?isNewCuration=${xml.isNewCuration}`,
          inference: 'rdfs',
          resolveUrls: true,
        }),
      });
      if (!response || response.status !== 200) {
        return commit(
          'setSnackbar',
          {
            message: 'Something went wrong during the request',
            action: () => dispatch('approveCuration', { xml }),
          },
          { root: true }
        );
      }
      return commit('setDialogBox', true, { root: true });
    } catch (error) {
      commit(
        'setSnackbar',
        {
          message: 'An error occurred during submission',
          duration: 7000,
        },
        { root: true }
      );
    }
  },

  async requestApproval(
    { commit, rootGetters, dispatch }: Context,
    { curationId, isNew }: { curationId: string; isNew: boolean }
  ): Promise<void> {
    const isAdmin = rootGetters['auth/isAdmin'];
    const token = rootGetters['auth/token'];
    if (isAdmin) {
      return commit(
        'setSnackbar',
        {
          message: 'This action is only available to non administrator',
          duration: 7000,
        },
        { root: true }
      );
    }
    try {
      const response = await fetch('/api/curate/approval', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
        body: JSON.stringify({ curationId, isNew }),
      });
      if (!response || response.status !== 200) {
        return commit(
          'setSnackbar',
          {
            message: 'Something went wrong during the request',
            action: () => dispatch('requestApproval', { curationId, isNew }),
          },
          { root: true }
        );
      }
      return commit(
        'setSnackbar',
        {
          message: 'Approval request is successful',
          duration: 7000,
        },
        { root: true }
      );
    } catch (error) {
      return commit(
        'setSnackbar',
        {
          message: 'Something went wrong during the request',
          action: () => dispatch('requestApproval', { curationId, isNew }),
        },
        { root: true }
      );
    }
  },
  async submitXmlFiles({ commit, rootGetters }: Context, files: { file: File }[]): Promise<void> {
    const token = rootGetters['auth/token'];
    try {
      const formData = new FormData();
      files.forEach(({ file }) => formData.append('uploadfile', file));

      const response = await fetch('/api/curate/xml', {
        method: 'POST',
        headers: {
          // 'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
        body: formData,
      });

      if (response && response.status === 201) {
        const { totalXMLFiles, failedXML } = await response.json();
        if (failedXML === 0) {
          commit(
            'setSnackbar',
            {
              message: 'Your XML has been successfully submitted.',
              duration: 10000,
            },
            { root: true }
          );
          router.push('/explorer/xmls');
          return;
        } else {
          commit(
            'setSnackbar',
            {
              message: `Submission failed for ${failedXML} out of ${totalXMLFiles} entries`,
              callToActionText: 'Click to view',
              action: () => router.push('/explorer/xmls'),
            },
            { root: true }
          );
          return;
        }
      }
    } catch (error: any) {
      return commit(
        'setSnackbar',
        { message: error.message ?? 'Something went wrong during the request' },
        { root: true }
      );
    }
  },
  async deleteEntityFiles(
    { rootGetters }: Context,
    payload: { distribution: string[]; thumbnail?: string }
  ): Promise<void> {
    const { distribution, thumbnail } = payload;
    if (!distribution.length && !thumbnail) return;

    const token = rootGetters['auth/token'];
    if (thumbnail) {
      // Enable this url definition below for local testing
      // const url = thumbnail.replace(
      //   'http://restful:3001',
      //   'http://localhost/api'
      // );
      // await fetch(url, {
      await fetch(thumbnail, {
        method: 'DELETE',
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json',
          Authorization: 'Bearer ' + token,
        },
      });
    }

    if (distribution.length) {
      for (const dist of distribution) {
        // Enable this url definition below for local testing
        // const url = dist.replace('http://restful:3001', 'http://localhost/api');
        // await fetch(url, {
        await fetch(dist, {
          method: 'DELETE',
          headers: {
            Accept: 'application/json',
            'Content-Type': 'application/json',
            Authorization: 'Bearer ' + token,
          },
        });
      }
    }
  },
  async fetchChangeLogs({ commit }: Context, curationId: string): Promise<void> {
    const url = `/api/curate/changelogs/${curationId}`;
    const resp = await fetch(url, {
      method: 'GET',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
    });

    if (resp.status !== 200) {
      // throw new Error(resp.statusText || 'Server error, cannot fetch change logs');
      return commit(
        'setSnackbar',
        { message: resp.statusText || 'Server error, cannot fetch change logs' },
        { root: true }
      );
    }
    const response = await resp.json();

    const parseLogs = response?.changes?.map((log: any) => ({
      user: log.user,
      timestamp: log.date,
      changes: log.change[0] || 'No details available',
    }));
    commit('setChangeLogs', parseLogs || []);
  },
};
