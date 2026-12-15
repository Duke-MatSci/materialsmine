const { ApolloError } = require('apollo-server-express');

function errorFormater (message, code) {
  const err = new ApolloError(message);
  err.extensions.code = code;
  err.extensions.message = message;
  return err;
}

module.exports = errorFormater;
