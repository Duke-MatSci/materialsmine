const { userRoles } = require('../../../../config/constant');
const User = require('../../../models/user');
const errorFormater = require('../../../utils/errorFormater');

const userMutation = {
  updateUser: async (_, { input }, { user, req, isAuthenticated }) => {
    req.logger.info('updateUser Function Entry:', user._id);
    if (!isAuthenticated) return errorFormater('not authenticated', 401);

    try {
      const isAdmin = user.roles === userRoles.isAdmin;
      const isSelf = String(user._id) === String(input._id);

      if (input.roles && !isAdmin) { return errorFormater('Only admin can upgrade user roles', 409); }
      if (!isSelf && !isAdmin) { return errorFormater('You can only update your own profile', 403); }

      const allowedFields = { _id: input._id };
      if (input.alias !== undefined) allowedFields.alias = input.alias;
      if (input.givenName !== undefined) allowedFields.givenName = input.givenName;
      if (input.surName !== undefined) allowedFields.surName = input.surName;
      if (isAdmin && input.roles !== undefined) allowedFields.roles = input.roles;

      const updatedUser = await User.findOneAndUpdate(
        { _id: allowedFields._id },
        { $set: allowedFields },
        { lean: true, new: true }
      ).select('-apiAccess');
      if (!updatedUser) return errorFormater('user not found', 404);
      return updatedUser;
    } catch (error) {
      return errorFormater(error.message, 500);
    }
  },

  deleteUser: async (_, { input }, { user, req, isAuthenticated }) => {
    req.logger.info('deleteUser Function Entry:', user._id);
    if (!isAuthenticated) return errorFormater('not authenticated', 401);
    try {
      if (user.roles !== userRoles.isAdmin) { return errorFormater('Only admin can delete users', 409); }
      const { deletedCount } = await User.deleteMany({
        _id: { $in: input.ids }
      });

      return Boolean(deletedCount);
    } catch (error) {
      return errorFormater(error.message, 500);
    }
  }
};

module.exports = userMutation;
