const { expect } = require('chai');
const sinon = require('sinon');
const axios = require('axios');
const elasticSearch = require('../../src/utils/elasticSearch');
const DatasetId = require('../../src/models/datasetId');
const DatasetProperty = require('../../src/models/datasetProperty');
const { userRoles } = require('../../config/constant');
const { tokenFor, buildApp, send } = require('./routeHarness');

const userId = '60d5f4b8f5f3a3e7a1bce100';

const adminClaims = { _id: userId, roles: userRoles.isAdmin };
const memberClaims = { _id: userId, roles: userRoles.member };

// Non-admin claim sets beyond the member role, spread over the routes.
const otherNonAdminClaims = [
  { name: 'no roles claim', claims: { _id: userId } },
  { name: "roles 'admin'", claims: { _id: userId, roles: 'admin' } },
  { name: "roles 'ISADMIN'", claims: { _id: userId, roles: 'ISADMIN' } },
  {
    name: "roles ['isAdmin']",
    claims: { _id: userId, roles: [userRoles.isAdmin] }
  },
  {
    name: 'isAdmin true without the isAdmin role',
    claims: { _id: userId, isAdmin: true, roles: userRoles.member }
  },
  {
    name: 'isAdmin true and no roles claim',
    claims: { _id: userId, isAdmin: true }
  },
  {
    name: 'service token with no user',
    claims: { apiKey: 'x', isInternal: true }
  },
  { name: 'request-id token with no user', claims: { reqId: 'abc-123' } }
];

const esDoc = { type: 'charts', doc: { identifier: 'chart-1' } };

// Each route names the stubbed side effect its handler reaches first, and
// the status the handler answers an admin with when that side effect works.
const adminOnlyRoutes = [
  { method: 'GET', path: '/admin/es', ran: (s) => s.ping, adminStatus: 200 },
  {
    method: 'POST',
    path: '/admin/es',
    ran: (s) => s.initES,
    adminStatus: 200
  },
  {
    method: 'PUT',
    path: '/admin/es',
    body: esDoc,
    ran: (s) => s.indexDocument,
    adminStatus: 200
  },
  {
    method: 'DELETE',
    path: '/admin/es',
    body: esDoc,
    ran: (s) => s.deleteSingleDoc,
    adminStatus: 200
  },
  {
    method: 'DELETE',
    path: '/admin/es/delete-index/samples',
    ran: (s) => s.deleteIndex,
    adminStatus: 200
  },
  {
    method: 'POST',
    path: '/admin/populate-datasets-properties',
    ran: (s) => s.datasetPropertyFind,
    adminStatus: 201
  },
  {
    method: 'POST',
    path: '/admin/populate-datasets',
    ran: (s) => s.datasetIdSave,
    adminStatus: 201
  },
  {
    method: 'GET',
    path: '/admin/deployment/tags',
    ran: (s) => s.axiosRequest,
    adminStatus: 200
  },
  {
    method: 'POST',
    path: '/admin/deployment/general',
    body: { version: 'latest' },
    ran: (s) => s.axiosRequest,
    adminStatus: 200
  },
  {
    method: 'POST',
    path: '/admin/deployment/ontology',
    body: { version: 'latest' },
    ran: (s) => s.axiosRequest,
    adminStatus: 200
  },
  {
    method: 'GET',
    path: '/admin/deployment/status/general',
    ran: (s) => s.axiosRequest,
    adminStatus: 200
  },
  {
    method: 'DELETE',
    path: '/mn/delete-nanopub',
    ran: (s) => s.axiosRequest,
    adminStatus: 200
  },
  {
    method: 'DELETE',
    path: '/knowledge/sparql',
    body: { query: 'ASK {}' },
    ran: (s) => s.axiosPost,
    adminStatus: 200
  }
];

const routeName = ({ method, path }) => `${method} ${path}`;

describe('Admin-only routes', function () {
  let server;
  let port;
  let stubs;

  before((done) => {
    server = buildApp().listen(0, '127.0.0.1', () => {
      port = server.address().port;
      done();
    });
  });

  after((done) => {
    server.close(done);
  });

  beforeEach(() => {
    stubs = {
      ping: sinon.stub(elasticSearch, 'ping').resolves(true),
      initES: sinon.stub(elasticSearch, 'initES').resolves({ ok: true }),
      indexDocument: sinon
        .stub(elasticSearch, 'indexDocument')
        .resolves({ result: 'created' }),
      deleteSingleDoc: sinon
        .stub(elasticSearch, 'deleteSingleDoc')
        .resolves({ deleted: 1 }),
      refreshIndices: sinon
        .stub(elasticSearch, 'refreshIndices')
        .resolves(true),
      deleteIndex: sinon
        .stub(elasticSearch, 'deleteIndex')
        .resolves({ acknowledged: true }),
      datasetPropertyFind: sinon.stub(DatasetProperty, 'find').returns({
        countDocuments: () => Promise.resolve(1),
        select: () =>
          Promise.resolve([{ attribute: 'loss', label: 'Loss Modulus' }])
      }),
      datasetIdSave: sinon.stub(DatasetId.prototype, 'save').resolves({
        _id: '60d5f4b8f5f3a3e7a1bce101',
        samples: [],
        status: 'WORK IN PROGRESS',
        createdAt: new Date(0)
      }),
      axiosRequest: sinon.stub(axios, 'request').resolves({
        status: 200,
        headers: {},
        data: { results: [{ name: 'latest' }] }
      }),
      axiosPost: sinon.stub(axios, 'post').resolves({ data: { boolean: true } })
    };
  });

  afterEach(() => sinon.restore());

  const expectForbiddenAndNotRun = (response, route) => {
    expect(response.status).to.equal(403);
    expect(response.body.message).to.equal('User is forbidden');
    expect(route.ran(stubs).called).to.equal(false);
  };

  adminOnlyRoutes.forEach((route) => {
    context(routeName(route), () => {
      it('runs the handler for a token with the isAdmin role', async () => {
        const response = await send(port, {
          ...route,
          token: tokenFor(adminClaims)
        });
        expect(response.status).to.equal(route.adminStatus);
        expect(route.ran(stubs).called).to.equal(true);
      });

      it('answers 403 to a member and does not run the handler', async () => {
        const response = await send(port, {
          ...route,
          token: tokenFor(memberClaims)
        });
        expectForbiddenAndNotRun(response, route);
      });
    });
  });

  context('other non-admin tokens', () => {
    otherNonAdminClaims.forEach(({ name, claims }, index) => {
      const route = adminOnlyRoutes[(index * 5) % adminOnlyRoutes.length];
      it(`answers 403 on ${routeName(route)} for ${name}`, async () => {
        const response = await send(port, {
          ...route,
          token: tokenFor(claims)
        });
        expectForbiddenAndNotRun(response, route);
      });
    });
  });

  context('role check before input validation', () => {
    ['PUT', 'DELETE'].forEach((method) => {
      const route = adminOnlyRoutes.find(
        (r) => r.method === method && r.path === '/admin/es'
      );

      it(`answers 403 to a member's ${method} /admin/es with no doc`, async () => {
        const response = await send(port, {
          method,
          path: '/admin/es',
          body: {},
          token: tokenFor(memberClaims)
        });
        expectForbiddenAndNotRun(response, route);
      });

      it(`answers 422 to an admin's ${method} /admin/es with no doc`, async () => {
        const response = await send(port, {
          method,
          path: '/admin/es',
          body: {},
          token: tokenFor(adminClaims)
        });
        expect(response.status).to.equal(422);
        expect(route.ran(stubs).called).to.equal(false);
      });
    });
  });

  context('requests without a token', () => {
    [
      'POST /admin/es',
      'DELETE /mn/delete-nanopub',
      'DELETE /knowledge/sparql'
    ].forEach((name) => {
      const route = adminOnlyRoutes.find((r) => routeName(r) === name);
      it(`answers 401 on ${name} and does not run the handler`, async () => {
        const response = await send(port, route);
        expect(response.status).to.equal(401);
        expect(response.body.message).to.equal('Not authenticated.');
        expect(route.ran(stubs).called).to.equal(false);
      });
    });
  });

  context('GET /admin/populate-datasets-properties', () => {
    it('answers a search without a token', async () => {
      const response = await send(port, {
        method: 'GET',
        path: '/admin/populate-datasets-properties?search=Loss'
      });
      expect(response.status).to.equal(200);
      expect(response.body.data).to.deep.equal([
        { attribute: 'loss', label: 'Loss Modulus' }
      ]);
    });
  });
});
