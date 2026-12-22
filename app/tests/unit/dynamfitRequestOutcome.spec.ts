/**
 * What explorer/fetchDynamfitData tells its caller, run against the store's
 * real modules — no DOM needed, and the jsdom environment cannot boot in the
 * client image (canvas native binding is unbuilt there).
 *
 * @jest-environment node
 */

// The router, the curation module and the application store that the SPARQL
// helpers import all need a real document or window at import time. Nothing
// under test touches them.
jest.mock('@/router', () => ({ __esModule: true, default: { push: jest.fn(), currentRoute: {} } }));
jest.mock('@/store', () => ({ __esModule: true, default: {} }));
jest.mock('@/store/modules/explorer/curation', () => ({ __esModule: true, default: {} }));

import { createStore } from 'vuex';
import auth from '@/store/modules/auth/index';
import explorer from '@/store/modules/explorer/index';
import misc from '@/store/modules/misc/index';

const FIELDS = { file_name: 'epoxy.tsv', domain: 'frequency', Tg: 'warm' };
const EARLIER = { 'complex-chart': 'earlier chart' };
const FRESH = { 'complex-chart': 'fresh chart' };

const answer = (status: number, body: unknown) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
});

const makeStore = (): any => {
  const store = createStore({ modules: { auth, explorer, misc } } as any);
  store.commit('explorer/setDynamfitData', EARLIER);
  return store;
};

const send = (store: any, fields: Record<string, unknown> = FIELDS): Promise<unknown> =>
  store.dispatch('explorer/fetchDynamfitData', fields);

const sentBodies = (): unknown[] =>
  (globalThis as any).fetch.mock.calls.map((call: any[]) => JSON.parse(call[1].body));

describe('explorer/fetchDynamfitData', () => {
  let fetchMock: jest.Mock;

  beforeEach(() => {
    fetchMock = jest.fn();
    (globalThis as any).fetch = fetchMock;
    (globalThis as any).localStorage = {
      getItem: () => null,
      setItem: () => undefined,
      removeItem: () => undefined,
    };
  });

  it('resolves to true once the results are in the store, warnings or not', async () => {
    const store = makeStore();
    const warned = { ...FRESH, warnings: ['Tg is near the edge.', 'Two rows dropped.'] };
    fetchMock
      .mockResolvedValueOnce(answer(200, { response: FRESH }))
      .mockResolvedValueOnce(answer(200, { response: warned }));

    const plain = await send(store);
    expect(store.state.explorer.dynamfitData).toEqual(FRESH);
    expect(store.state.misc.snackbar.message).toBe('');

    const cautioned = await send(store);
    expect(store.state.explorer.dynamfitData).toEqual(warned);
    expect(store.state.misc.snackbar).toMatchObject({
      message: 'Tg is near the edge. Two rows dropped.',
      duration: 8000,
    });
    expect([plain, cautioned]).toEqual([true, true]);
  });

  // A refusal the user can correct times out; the rest wait with a Retry.
  const TIMED = { type: 'error', duration: 3000, action: null };
  const RETRY = {
    type: 'error',
    duration: false,
    action: expect.any(Function),
    callToActionText: 'Retry',
  };

  it.each([
    [
      'a 400',
      () => Promise.resolve(answer(400, { message: 'Tg must be a number' })),
      { message: 'Tg must be a number', ...TIMED },
    ],
    [
      'a 404',
      () => Promise.resolve(answer(404, { message: 'File not found' })),
      { message: 'File not found', ...RETRY },
    ],
    [
      'a 500',
      () => Promise.resolve(answer(500, { message: 'Traceback' })),
      { message: 'Internal Server Error', ...RETRY },
    ],
    [
      'a network failure',
      () => Promise.reject(new TypeError('Failed to fetch')),
      { message: 'Failed to fetch', ...RETRY },
    ],
    [
      'an expired session',
      () => Promise.resolve(answer(401, { message: 'jwt expired' })),
      {
        message: 'Your session expired. Please log in again.',
        callToActionText: 'Log in',
      },
    ],
  ])(
    'resolves to false and keeps the earlier results after %s',
    async (_name, respond: () => Promise<unknown>, snackbar) => {
      const store = makeStore();
      fetchMock.mockImplementation(respond);

      const outcome = await send(store);
      expect(store.state.explorer.dynamfitData).toEqual(EARLIER);
      expect(store.state.misc.snackbar).toMatchObject(snackbar);
      expect(outcome).toBe(false);
    }
  );

  it('resolves to false without a request when no file is named', async () => {
    const store = makeStore();

    const outcome = await send(store, { ...FIELDS, file_name: '' });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(store.state.explorer.dynamfitData).toEqual(EARLIER);
    expect(outcome).toBe(false);
  });

  it.each([
    ['results arrive', answer(200, { response: { ...FRESH, warnings: ['Two rows dropped.'] } })],
    ['an error arrives', answer(404, { message: 'File not found' })],
  ])('resolves to false, silently, when %s after a reset', async (_name, late) => {
    const store = makeStore();
    let arrive: (value: unknown) => void = () => undefined;
    fetchMock.mockReturnValue(
      new Promise((resolve) => {
        arrive = resolve;
      })
    );

    const request = send(store);
    store.commit('explorer/resetDynamfitData');
    const sinceReset = { 'complex-chart': 'chart since the reset' };
    store.commit('explorer/setDynamfitData', sinceReset);
    arrive(late);

    const outcome = await request;
    expect(store.state.explorer.dynamfitData).toEqual(sinceReset);
    expect(store.state.misc.snackbar.message).toBe('');
    expect(outcome).toBe(false);
  });

  it("runs the caller's retry from the message's button, and does not send it", async () => {
    const store = makeStore();
    const retry = jest.fn();
    fetchMock.mockResolvedValue(answer(404, { message: 'File not found' }));

    await send(store, { ...FIELDS, retry });
    expect(retry).not.toHaveBeenCalled();
    await store.state.misc.snackbar.action();

    expect(retry).toHaveBeenCalledTimes(1);
    expect(sentBodies()).toEqual([FIELDS]);
  });

  it("repeats the same request from the message's button without a retry", async () => {
    const store = makeStore();
    fetchMock
      .mockResolvedValueOnce(answer(404, { message: 'File not found' }))
      .mockResolvedValueOnce(answer(200, { response: FRESH }));

    await send(store);
    await store.state.misc.snackbar.action();

    expect(sentBodies()).toEqual([FIELDS, FIELDS]);
    expect(store.state.explorer.dynamfitData).toEqual(FRESH);
  });
});
