const { userRoles } = require('../../config/constant');
const { deleteUploadedFiles } = require('../utils/fileManager');
const { errorWriter } = require('../utils/logWriter');

/**
 * Lets a request through only when the token verified by isAuth carries
 * the admin role; any other signed-in caller gets 403 and, as with
 * isAuth's rejections, the files uploaded with the request are deleted.
 */
module.exports = (req, res, next) => {
  if (req.user?.roles !== userRoles.isAdmin) {
    deleteUploadedFiles(req);
    throw errorWriter(req, 'User is forbidden', 'isAdmin.js', 403);
  }
  next();
};
