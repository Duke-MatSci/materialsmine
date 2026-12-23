const jwtService = require('../utils/jwtService');
const { errorWriter } = require('../utils/logWriter');

exports.getInternal = (req, res, next) => {
  const isInternal = req.get('Authorization')?.split(' ')[1];
  let decodedToken;
  if (!isInternal) {
    throw errorWriter(req, 'Not authorized.', 'getInternal()', 403);
  }
  try {
    decodedToken = jwtService.decodeToken(req, isInternal);
  } catch (err) {
    // decodeToken() classifies the failure: 401 when the token itself is at
    // fault (expired, malformed, bad signature), 500 for anything else.
    throw errorWriter(req, err, 'getInternal()', err.statusCode);
  }
  req.internal = decodedToken;
  next();
};

exports.setInternal = (req, payload) => {
  let signedToken;
  try {
    signedToken = jwtService.signToken(req, {
      ...payload,
      isInternal: true
    });

    return signedToken;
  } catch (err) {
    throw errorWriter(req, err, 'getInternal()', 500);
  }
};
