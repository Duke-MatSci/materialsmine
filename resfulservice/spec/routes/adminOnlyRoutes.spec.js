require('web-streams-polyfill/dist/polyfill.js');
const http = require('http');
const express = require('express');
const { expect } = require('chai');
const sinon = require('sinon');
const axios = require('axios');
const adminRoutes = require('../../src/routes/admin');
const managedServiceRoutes = require('../../src/routes/managed-service');
const elasticSearch = require('../../src/utils/elasticSearch');
const DatasetId = require('../../src/models/datasetId');
const DatasetProperty = require('../../src/models/datasetProperty');
const { signToken } = require('../../src/utils/jwtService');
const { userRoles } = require('../../config/constant');

const env = {
  TKNS: 'adminRouteGuardTestSecret',
  DEPLOYMENT_SECRET: 'deploymentSecret',
  DEPLOYMENT_ADDRESS: 'http://deployment.invalid',
  DOCKER_HUB_ADDRESS: 'http://dockerhub.invalid',
  MANAGED_SERVICE_ADDRESS: 'http://managedservice.invalid'
};

const silentLogger = [
  'emerg', 'alert', 'crit', 'error', 'warn', 'notice', 'info', 'debug'
].reduce((logger, level) => ({ ...logger, [level]: () => {} }), {});

const userId = '60d5f4b8f5f3a3e7a1bce100';
const tokenFor = (payload) => signToken({ env }, payload);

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
    method: 'POST',
    path: '/mn/chemprops/init',
    ran: (s) => s.axiosRequest,
    adminStatus: 200
  }
];

const routeName = ({ method, path }) => `${method} ${path}`;

const buildApp = () => {
  const app = express();
  app.use(express.json());
  app.use((req, res, next) => {
    req.logger = silentLogger;
    req.env = env;
    next();
  });
  app.use('/admin', adminRoutes);
  app.use('/mn', managedServiceRoutes);
  app.use((error, req, res, next) => {
    res
      .status(error.statusCode || 500)
      .json({ message: error.message, data: error.data });
  });
  return app;
};

const send = (port, { method, path, body, token }) =>
  new Promise((resolve, reject) => {
    const payload = body === undefined ? undefined : JSON.stringify(body);
    const headers = {};
    if (payload !== undefined) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = Buffer.byteLength(payload);
    }
    if (token) headers.Authorization = `Bearer ${token}`;
    const request = http.request(
      { host: '127.0.0.1', port, method, path, headers, agent: false },
      (response) => {
        let raw = '';
        response.setEncoding('utf8');
        response.on('data', (chunk) => (raw += chunk));
        response.on('end', () => {
          let parsed;
          try {
            parsed = raw ? JSON.parse(raw) : undefined;
          } catch (err) {
            parsed = raw;
          }
          resolve({ status: response.statusCode, body: parsed });
        });
      }
    );
    request.on('error', reject);
    if (payload !== undefined) request.write(payload);
    request.end();
  });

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
      })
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
    ['POST /admin/es', 'POST /mn/chemprops/init'].forEach((name) => {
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
