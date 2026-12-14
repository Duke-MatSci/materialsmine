const {expect} = require('chai');
const sinon = require('sinon');
const jwt = require('jsonwebtoken');
const { logger } = require('../common/utils');
const { signToken, decodeToken } = require('../../src/utils/jwtService');

// Returns the thrown error instead of asserting inside a catch block, so a
// failed expectation cannot be swallowed by the same catch.
const thrownBy = (fn) => {
  try {
    fn();
  } catch (err) {
    return err;
  }
  return null;
};

describe('jwtService', function () {
  afterEach(() => sinon.restore());

  const env = { TKNS: 'testToken' };
  const req = { logger, env };

  context('decodeToken', function () {
    it('returns the payload for a valid token', function () {
      const token = signToken(req, { userId: 'testuser' });
      expect(decodeToken(req, token).userId).to.equal('testuser');
    });

    it('rejects an expired token with 401', function () {
      // signToken honours req.timer, so a negative window mints an already
      // expired token without needing a fake clock.
      const token = signToken({ ...req, timer: '-1s' }, { userId: 'testuser' });
      const err = thrownBy(() => decodeToken(req, token));

      expect(err).to.be.instanceOf(Error);
      expect(err.name).to.equal('TokenExpiredError');
      expect(err.statusCode).to.equal(401);
    });

    it('rejects a malformed token with 401', function () {
      const err = thrownBy(() => decodeToken(req, 'garbage'));

      expect(err).to.be.instanceOf(Error);
      expect(err.name).to.equal('JsonWebTokenError');
      expect(err.statusCode).to.equal(401);
    });

    it('rejects a token signed with a different secret with 401', function () {
      const token = signToken(
        { ...req, env: { TKNS: 'someOtherToken' } },
        { userId: 'testuser' }
      );
      const err = thrownBy(() => decodeToken(req, token));

      expect(err).to.be.instanceOf(Error);
      expect(err.message).to.equal('invalid signature');
      expect(err.statusCode).to.equal(401);
    });

    it('keeps 500 for a failure that is not a jsonwebtoken error', function () {
      sinon.stub(jwt, 'verify').throws(new TypeError('boom'));
      const err = thrownBy(() => decodeToken(req, 'anything'));

      expect(err).to.be.instanceOf(TypeError);
      expect(err.statusCode).to.equal(500);
    });
  });
});
