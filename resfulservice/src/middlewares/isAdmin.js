const { userRoles } = require('../../config/constant');
const { errorWriter } = require('../utils/logWriter');

/**
 * Lets a request through only when the token verified by isAuth carries
 * the admin role; any other signed-in caller gets 403.
 */
module.exports = (req, res, next) => {
  if (req.user?.roles !== userRoles.isAdmin) {
    throw errorWriter(req, 'User is forbidden', 'isAdmin.js', 403);
  }
  next();
};
