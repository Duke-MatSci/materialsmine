require('web-streams-polyfill/dist/polyfill.js');
const http = require('http');
const express = require('express');
const adminRoutes = require('../../src/routes/admin');
const managedServiceRoutes = require('../../src/routes/managed-service');
const invalidRoutes = require('../../src/routes/invalid');
const { signToken } = require('../../src/utils/jwtService');

const env = {
  TKNS: 'adminRouteGuardTestSecret',
  DEPLOYMENT_SECRET: 'deploymentSecret',
  DEPLOYMENT_ADDRESS: 'http://deployment.invalid',
  DOCKER_HUB_ADDRESS: 'http://dockerhub.invalid',
  MANAGED_SERVICE_ADDRESS: 'http://managedservice.invalid'
};

const silentLogger = [
  'emerg', 'alert', 'crit', 'error', 'warn', 'notice', 'info', 'debug'
].reduce((logger, level) => ({ ...logger, [level]: () => {} }), {});

const tokenFor = (payload) => signToken({ env }, payload);

// Mounts the routers, the catch-all and the error handler as server.js does.
const buildApp = () => {
  const app = express();
  app.use(express.json());
  app.use((req, res, next) => {
    req.logger = silentLogger;
    req.env = env;
    next();
  });
  app.use('/admin', adminRoutes);
  app.use('/mn', managedServiceRoutes);
  app.use('/*', invalidRoutes);
  app.use((error, req, res, next) => {
    res
      .status(error.statusCode || 500)
      .json({ message: error.message, data: error.data });
  });
  return app;
};

const send = (port, { method, path, body, token }) =>
  new Promise((resolve, reject) => {
    const payload = body === undefined ? undefined : JSON.stringify(body);
    const headers = {};
    if (payload !== undefined) {
      headers['Content-Type'] = 'application/json';
      headers['Content-Length'] = Buffer.byteLength(payload);
    }
    if (token) headers.Authorization = `Bearer ${token}`;
    const request = http.request(
      { host: '127.0.0.1', port, method, path, headers, agent: false },
      (response) => {
        let raw = '';
        response.setEncoding('utf8');
        response.on('data', (chunk) => (raw += chunk));
        response.on('end', () => {
          let parsed;
          try {
            parsed = raw ? JSON.parse(raw) : undefined;
          } catch (err) {
            parsed = raw;
          }
          resolve({ status: response.statusCode, body: parsed });
        });
      }
    );
    request.on('error', reject);
    if (payload !== undefined) request.write(payload);
    request.end();
  });

module.exports = { env, tokenFor, buildApp, send };
