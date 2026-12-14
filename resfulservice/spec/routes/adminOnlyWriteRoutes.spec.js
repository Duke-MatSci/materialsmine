const fs = require('fs');
const os = require('os');
const path = require('path');
const { expect } = require('chai');
const sinon = require('sinon');
const axios = require('axios');
const elasticSearch = require('../../src/utils/elasticSearch');
const Builder = require('../../src/utils/curation-builder');
const CH = require('../../src/utils/curation-utility');
const JobsController = require('../../src/controllers/jobs');
const XmlData = require('../../src/models/xmlData');
const CuratedSample = require('../../src/models/curatedSamples');
const PixelData = require('../../src/models/pixelated');
const { userRoles } = require('../../config/constant');
const { tokenFor, buildApp, send } = require('./routeHarness');

const userId = '60d5f4b8f5f3a3e7a1bce100';
const xmlId = '60d5f4b8f5f3a3e7a1bce102';

const adminClaims = { _id: userId, roles: userRoles.isAdmin };
const memberClaims = { _id: userId, roles: userRoles.member };

const otherNonAdminClaims = [
  { name: 'no roles claim', claims: { _id: userId } },
  { name: "roles 'admin'", claims: { _id: userId, roles: 'admin' } },
  {
    name: "roles ['isAdmin']",
    claims: { _id: userId, roles: [userRoles.isAdmin] }
  },
  {
    name: 'isAdmin true without the isAdmin role',
    claims: { _id: userId, isAdmin: true, roles: userRoles.member }
  },
  {
    name: 'service token with no user',
    claims: { apiKey: 'x', isInternal: true }
  },
  { name: 'request-id token with no user', claims: { reqId: 'abc-123' } }
];

const csvFile = (name) => ({ name, type: 'text/csv', content: 'x,y\n1,2\n' });

// Each route names the stubbed side effect its handler reaches first, and
// the status the handler answers an admin with when the stubs succeed.
const writeRoutes = [
  {
    method: 'POST',
    path: '/pixelated',
    files: [csvFile('pixels.csv')],
    ran: (s) => s.pixelFindOne,
    adminStatus: 201
  },
  {
    method: 'PUT',
    path: '/pixelated',
    body: { dataExists: 'true' },
    files: [csvFile('pixels.csv')],
    ran: (s) => s.pixelDeleteMany,
    adminStatus: 201
  },
  {
    method: 'POST',
    path: '/jobs/xml/adjust-status',
    body: { status: 'Approved', text: xmlId },
    ran: (s) => s.xmlUpdateMany,
    adminStatus: 200
  },
  {
    method: 'POST',
    path: '/curate/publish',
    body: { xml: '<PolymerNanocomposite><ID>L1_S1</ID></PolymerNanocomposite>' },
    ran: (s) => s.transformXmlToNanopub,
    adminStatus: 200
  },
  {
    method: 'POST',
    path: `/curate/dataset/${xmlId}/submit-kg`,
    body: { distribution: ['http://files.invalid/data.csv'] },
    ran: (s) => s.transformSddToNanopub,
    adminStatus: 200
  }
];

const routeName = ({ method, path }) => `${method} ${path}`;
const findRoute = (name) => writeRoutes.find((r) => routeName(r) === name);

describe('Admin-only write routes', function () {
  let filesDirectory;
  let server;
  let port;
  let stubs;

  before((done) => {
    filesDirectory = fs.mkdtempSync(path.join(os.tmpdir(), 'admin-writes-'));
    server = buildApp({ filesDirectory }).listen(0, '127.0.0.1', () => {
      port = server.address().port;
      done();
    });
  });

  after((done) => {
    server.close(() => {
      fs.rmSync(filesDirectory, { recursive: true, force: true });
      done();
    });
  });

  beforeEach(() => {
    const nanopub = { nanopubId: 'np-1', nanopub: {}, assertionId: 'a-1' };
    stubs = {
      pixelFindOne: sinon.stub(PixelData, 'findOne').resolves(null),
      pixelDeleteMany: sinon.stub(PixelData, 'deleteMany').resolves({}),
      pixelInsertMany: sinon.stub(PixelData, 'insertMany').resolves([]),
      // Rows only when the upload is on disk, so a 201 shows it was written.
      parseCSV: sinon
        .stub(CH, 'parseCSV')
        .callsFake(async (file) => (fs.existsSync(file) ? [{ x: '1' }] : [])),
      xmlUpdateMany: sinon
        .stub(XmlData, 'updateMany')
        .resolves({ modifiedCount: 1 }),
      xmlFind: sinon.stub(XmlData, 'find').resolves([{ _id: xmlId }]),
      curatedUpdateMany: sinon
        .stub(CuratedSample, 'updateMany')
        .resolves({ modifiedCount: 0 }),
      curatedFind: sinon.stub(CuratedSample, 'find').resolves([]),
      transformXmlToNanopub: sinon
        .stub(Builder, 'transformXmlToNanopub')
        .resolves(nanopub),
      transformSddToNanopub: sinon
        .stub(Builder, 'transformSddToNanopub')
        .resolves(nanopub),
      serializeAndValidate: sinon
        .stub(Builder, 'serializeAndValidate')
        .resolves({ success: true, result: { id: 'np-1' } }),
      updateStatus: sinon.stub(JobsController, 'updateStatus').resolves({}),
      indexDataset: sinon.stub(elasticSearch, 'indexDataset').resolves(),
      initES: sinon.stub(elasticSearch, 'initES').resolves({ ok: true }),
      axiosRequest: sinon
        .stub(axios, 'request')
        .rejects(new Error('no network in tests')),
      axiosGet: sinon
        .stub(axios, 'get')
        .rejects(new Error('no network in tests'))
    };
  });

  afterEach(() => sinon.restore());

  const expectForbiddenAndNotRun = (response, route) => {
    expect(response.status).to.equal(403);
    expect(response.body.message).to.equal('User is forbidden');
    expect(route.ran(stubs).called).to.equal(false);
  };

  // Lists uploads whose name ends with `name`, waiting briefly for the
  // asynchronous deletes to finish.
  const leftoverUploads = async (name) => {
    const left = () =>
      fs.readdirSync(filesDirectory).filter((f) => f.endsWith(name));
    for (let i = 0; i < 50 && left().length; i++) {
      await new Promise((resolve) => setTimeout(resolve, 10));
    }
    return left();
  };

  writeRoutes.forEach((route) => {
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
      const route = writeRoutes[index % writeRoutes.length];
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
    [
      {
        name: 'POST /pixelated',
        request: {},
        message: 'PixelData csv not uploaded'
      },
      {
        name: 'POST /jobs/xml/adjust-status',
        request: { body: {} },
        message: 'Status is required'
      },
      {
        name: 'POST /curate/publish',
        request: { body: {} },
        message: 'Provide "xml" (string/URL) or "xmls" (array).'
      },
      {
        name: `POST /curate/dataset/${xmlId}/submit-kg`,
        request: { body: {} },
        message: 'Dataset must have at least one distribution file'
      }
    ].forEach(({ name, request, message }) => {
      const route = findRoute(name);
      const incomplete = { method: route.method, path: route.path, ...request };

      it(`answers 403 to a member's incomplete ${name}`, async () => {
        const response = await send(port, {
          ...incomplete,
          token: tokenFor(memberClaims)
        });
        expectForbiddenAndNotRun(response, route);
      });

      it(`answers the handler's 400 to an admin's incomplete ${name}`, async () => {
        const response = await send(port, {
          ...incomplete,
          token: tokenFor(adminClaims)
        });
        expect(response.status).to.equal(400);
        expect(response.body.message).to.include(message);
        expect(route.ran(stubs).called).to.equal(false);
      });
    });
  });

  context('requests without a token', () => {
    writeRoutes.forEach((route) => {
      it(`answers 401 on ${routeName(route)} and does not run the handler`, async () => {
        const response = await send(port, route);
        expect(response.status).to.equal(401);
        expect(response.body.message).to.equal('Not authenticated.');
        expect(route.ran(stubs).called).to.equal(false);
      });
    });
  });

  context('uploads on a 403', () => {
    [
      { method: 'POST', path: '/pixelated', file: 'member-post-pixelated.csv' },
      { method: 'PUT', path: '/pixelated', file: 'member-put-pixelated.csv' },
      { method: 'POST', path: '/admin/es', file: 'member-post-es.csv' }
    ].forEach(({ method, path, file }) => {
      it(`leaves no uploaded file behind on a member's ${method} ${path}`, async () => {
        const response = await send(port, {
          method,
          path,
          body: { dataExists: 'true' },
          files: [csvFile(file)],
          token: tokenFor(memberClaims)
        });
        expect(response.status).to.equal(403);
        expect(response.body.message).to.equal('User is forbidden');
        expect(await leftoverUploads(file)).to.deep.equal([]);
      });
    });
  });
});
