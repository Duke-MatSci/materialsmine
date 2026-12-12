const jwt = require('jsonwebtoken');

function getTkns (req) {
  return req?.env?.TKNS || 'SeCrEtSDefault';
}

module.exports = {
  signToken: (req, payload) => {
    const logger = req.logger;
    try {
      const signed = jwt.sign(payload, getTkns(req), { expiresIn: req.timer ?? '8h' });
      return signed;
    } catch (err) {
      logger.error(`[signToken]: Failed to sign - ${err}`);
      err.statusCode = 500;
      throw err;
    }
  },

  decodeToken: (req, token) => {
    const logger = req.logger;
    try {
      const verified = jwt.verify(token, getTkns(req));
      return verified;
    } catch (err) {
      // TokenExpiredError and NotBeforeError both extend JsonWebTokenError, so
      // this covers every way the token itself can be at fault. Those are the
      // caller's problem, not ours; only a fault from outside jsonwebtoken is
      // a real server error.
      if (err instanceof jwt.JsonWebTokenError) {
        logger.warn(`[decodeToken]: ${err}`);
        err.statusCode = 401;
      } else {
        logger.error(`[decodeToken]: ${err}`);
        err.statusCode = 500;
      }
      throw err;
    }
  }
};
