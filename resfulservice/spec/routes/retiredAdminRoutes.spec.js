const { expect } = require('chai');
const sinon = require('sinon');
const User = require('../../src/models/user');
const DatasetProperty = require('../../src/models/datasetProperty');
const { userRoles } = require('../../config/constant');
const { tokenFor, buildApp, send } = require('./routeHarness');

const adminToken = tokenFor({
  _id: '60d5f4b8f5f3a3e7a1bce100',
  roles: userRoles.isAdmin
});

describe('Retired /admin routes', function () {
  let server;
  let port;

  before((done) => {
    server = buildApp().listen(0, '127.0.0.1', () => {
      port = server.address().port;
      done();
    });
  });

  after((done) => {
    server.close(done);
  });

  // Keep any account lookup or save inside the process.
  beforeEach(() => {
    sinon.stub(User, 'countDocuments').resolves(0);
    sinon.stub(User.prototype, 'save').resolves({});
    sinon.stub(DatasetProperty, 'find').returns({
      countDocuments: () => Promise.resolve(1),
      select: () =>
        Promise.resolve([{ attribute: 'loss', label: 'Loss Modulus' }])
    });
  });

  afterEach(() => sinon.restore());

  const expectCatchAllNotFound = (response) => {
    expect(response.status).to.equal(404);
    expect(response.body.message).to.equal('Contact Administrator');
  };

  context('POST /admin/login', () => {
    it('answers the catch-all 404 to a request without a token', async () => {
      const response = await send(port, {
        method: 'POST',
        path: '/admin/login'
      });
      expectCatchAllNotFound(response);
    });

    it('answers the catch-all 404 to a body carrying a token', async () => {
      const response = await send(port, {
        method: 'POST',
        path: '/admin/login',
        body: { token: 'external-service-token' }
      });
      expectCatchAllNotFound(response);
    });

    it('answers the catch-all 404 to an admin bearer token', async () => {
      const response = await send(port, {
        method: 'POST',
        path: '/admin/login',
        body: { token: 'external-service-token' },
        token: adminToken
      });
      expectCatchAllNotFound(response);
    });
  });

  context('GET /admin/store', () => {
    it('answers the catch-all 404 to a request without a token', async () => {
      const response = await send(port, {
        method: 'GET',
        path: '/admin/store'
      });
      expectCatchAllNotFound(response);
    });

    it('answers the catch-all 404 to an admin bearer token', async () => {
      const response = await send(port, {
        method: 'GET',
        path: '/admin/store',
        token: adminToken
      });
      expectCatchAllNotFound(response);
    });
  });

  context('remaining /admin routes', () => {
    it('still answers GET /admin/populate-datasets-properties', async () => {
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
