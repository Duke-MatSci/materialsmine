const { decodeToken } = require('../utils/jwtService');
const { deleteUploadedFiles } = require('../utils/fileManager');
const { errorWriter } = require('../utils/logWriter');

module.exports = (req, res, next) => {
  const authHeader = req?.headers?.authorization;
  if (!authHeader) {
    deleteUploadedFiles(req);
    // TODO (####): Update error writer to distinguish between logged error and response error
    // log.error('isAuth.js(): 401 - authHeader not provided');
    throw errorWriter(req, 'Not authenticated.', 'isAuth.js', 401);
  }
  const token = authHeader?.split(' ')[1];
  let decodedToken;
  try {
    decodedToken = decodeToken(req, token);
  } catch (err) {
    deleteUploadedFiles(req);
    // decodeToken() classifies the failure: 401 when the token itself is at
    // fault (expired, malformed, bad signature), 500 for anything else.
    throw errorWriter(req, err, 'isAuth.js', err.statusCode);
  }
  if (!decodedToken) {
    // log.error('isAuth.js(): 401 - decodedToken not found after jwt decode');
    deleteUploadedFiles(req);
    throw errorWriter(req, 'Not authenticated.', 'isAuth.js', 401);
  }

  req.userId = decodedToken.userId;
  req.user = decodedToken;
  next();
};
