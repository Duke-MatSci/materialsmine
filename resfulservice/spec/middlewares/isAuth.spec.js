const {expect} = require('chai');
const isAuth = require('../../src/middlewares/isAuth');
const {signToken} = require('../../src/utils/jwtService');
const { logger } = require('../common/utils');

describe('authValidation middleware service', function () {
  it('rejects unauthorized request', async function () {
    expect(isAuth.bind(this, {logger}, {}, () => {})).to.throw('Not authenticated.');
  });

  it('authorizes request', async function () {
    const env = {
      TKNS: 'testToken'
    };
    const tkn = await signToken({env}, {userId: 'testuser'});
    const req = {
      headers: {authorization: `Bearer ${tkn}`},
      env: env
    };
    isAuth(req, {}, () => {});
    expect(req.userId).to.equal('testuser');
  });

  // decodeToken is destructured at module load, so these use real tokens
  // rather than a stub, which would not bind to the captured reference.
  it('rejects an expired token with 401, not 500', async function () {
    const env = {
      TKNS: 'testToken'
    };
    const tkn = await signToken({env, logger, timer: '-1s'}, {userId: 'testuser'});
    const req = {
      headers: {authorization: `Bearer ${tkn}`},
      env,
      logger
    };

    let thrown;
    try {
      isAuth(req, {}, () => {});
    } catch (err) {
      thrown = err;
    }

    expect(thrown).to.be.an('error');
    expect(thrown.statusCode).to.equal(401);
    expect(thrown.message).to.equal('TokenExpiredError: jwt expired');
  });

  it('rejects a malformed token with 401', function () {
    const req = {
      headers: {authorization: 'Bearer garbage'},
      env: {TKNS: 'testToken'},
      logger
    };

    let thrown;
    try {
      isAuth(req, {}, () => {});
    } catch (err) {
      thrown = err;
    }

    expect(thrown).to.be.an('error');
    expect(thrown.statusCode).to.equal(401);
  });
});