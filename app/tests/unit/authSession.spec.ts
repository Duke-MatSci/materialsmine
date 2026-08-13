/**
 * Pure store-action tests — no DOM needed, and the jsdom environment cannot
 * boot in the client image (canvas native binding is unbuilt there).
 *
 * @jest-environment node
 */

// The auth module imports the router, which builds a web history at import
// time and needs a real document. Nothing under test touches it.
jest.mock('@/router', () => ({ __esModule: true, default: { push: jest.fn(), currentRoute: {} } }));

import authActions from '@/store/modules/auth/actions';
import miscActions from '@/store/modules/misc/actions';

describe('auth/sessionExpired', () => {
  it('clears the session and asks for a login, without navigating away', () => {
    const stored: Record<string, string> = { token: 'stale', userId: 'u1' };
    (globalThis as any).localStorage = {
      getItem: (k: string) => stored[k] ?? null,
      setItem: (k: string, v: string) => {
        stored[k] = v;
      },
      removeItem: (k: string) => {
        delete stored[k];
      },
    };

    const commit = jest.fn();
    (authActions as any).sessionExpired({ commit });

    expect(stored.token).toBeUndefined();
    expect(commit).toHaveBeenCalledWith('setAutoLogout');
    expect(commit).toHaveBeenCalledWith(
      'setUser',
      expect.objectContaining({ token: null }),
    );

    const snackbar = commit.mock.calls.find((call) => call[0] === 'setSnackbar')?.[1];
    expect(snackbar.message).toMatch(/session expired/i);
    expect(snackbar.callToActionText).toBe('Log in');
    // No duration means the prompt persists until the user acts on it.
    expect(snackbar.duration).toBeUndefined();
  });
});

describe('uploadFile', () => {
  // jest's node environment provides neither FormData nor Blob; the action only
  // packs the file into a form, and what is under test here is how it reads the
  // response back.
  class StubFormData {
    append(): void {
      /* the request body is never inspected */
    }
  }

  const invoke = (status: number, body: unknown) => {
    (globalThis as any).FormData = StubFormData;
    (globalThis as any).fetch = jest.fn().mockResolvedValue({
      ok: status >= 200 && status < 300,
      status,
      json: async () => body,
    });
    const commit = jest.fn();
    const dispatch = jest.fn();
    const promise = (miscActions as any).uploadFile(
      { commit, dispatch, rootGetters: { 'auth/token': 'a.b.c' } },
      { file: [{ name: 'sample.tsv' }] },
    );
    return { promise, commit, dispatch };
  };

  // The regression this file exists for: a rejected upload used to resolve with
  // an empty filename, and every caller that gates on that name — Tri-VE's
  // sample loader among them — did nothing at all, silently.
  it('rejects on an expired session instead of resolving empty', async () => {
    const { promise, commit, dispatch } = invoke(401, {
      message: 'TokenExpiredError: jwt expired',
    });

    await expect(promise).rejects.toThrow('Your session expired. Please log in again.');
    expect(dispatch).toHaveBeenCalledWith('auth/sessionExpired', null, { root: true });
    expect(commit).not.toHaveBeenCalled();
  });

  it('rejects with the server message on any other failure', async () => {
    const { promise, dispatch } = invoke(500, { message: 'Error uploading files' });

    await expect(promise).rejects.toThrow('Error uploading files');
    expect(dispatch).not.toHaveBeenCalled();
  });

  it('still returns the stored name on success', async () => {
    const { promise, commit } = invoke(201, {
      files: [{ filename: '/api/files/abc.tsv?isFileStore=true', swaggerFilename: 'abc.tsv' }],
    });

    await expect(promise).resolves.toEqual({
      fileName: 'abc.tsv',
      fileLink: '/api/files/abc.tsv?isFileStore=true',
    });
    expect(commit).toHaveBeenCalledWith('setUploadedFile', 'abc.tsv');
  });
});
