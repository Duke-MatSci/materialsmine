require('web-streams-polyfill/dist/polyfill.js');
const http = require('http');
const os = require('os');
const { join } = require('path');
const express = require('express');
const { fileMgr } = require('../../src/middlewares/fileStorage');
const adminRoutes = require('../../src/routes/admin');
const curationRoutes = require('../../src/routes/curation');
const pixelatedRoutes = require('../../src/routes/pixelated');
const managedServiceRoutes = require('../../src/routes/managed-service');
const jobsRoutes = require('../../src/routes/jobs');
const knowledgeRoutes = require('../../src/routes/kg-wrapper');
const invalidRoutes = require('../../src/routes/invalid');
const { signToken } = require('../../src/utils/jwtService');

const env = {
  TKNS: 'adminRouteGuardTestSecret',
  DEPLOYMENT_SECRET: 'deploymentSecret',
  DEPLOYMENT_ADDRESS: 'http://deployment.invalid',
  DOCKER_HUB_ADDRESS: 'http://dockerhub.invalid',
  MANAGED_SERVICE_ADDRESS: 'http://managedservice.invalid',
  // A directory that does not exist, so an upload sent to an app built
  // without its own files directory fails instead of landing anywhere.
  FILES_DIRECTORY: join(os.tmpdir(), 'route-harness-no-uploads')
};

const silentLogger = [
  'emerg', 'alert', 'crit', 'error', 'warn', 'notice', 'info', 'debug'
].reduce((logger, level) => ({ ...logger, [level]: () => {} }), {});

const tokenFor = (payload) => signToken({ env }, payload);

// Mounts the upload middleware, the routers, the catch-all and the error
// handler as server.js does. Uploads go to `filesDirectory`, which the
// caller creates and removes; req.env is set ahead of the upload middleware
// so that it picks that directory up.
const buildApp = ({ filesDirectory } = {}) => {
  const requestEnv = filesDirectory
    ? { ...env, FILES_DIRECTORY: filesDirectory }
    : env;
  const app = express();
  app.use(express.json());
  app.use((req, res, next) => {
    req.logger = silentLogger;
    req.env = requestEnv;
    next();
  });
  app.use(fileMgr);
  app.use('/admin', adminRoutes);
  app.use('/curate', curationRoutes);
  app.use('/pixelated', pixelatedRoutes);
  app.use('/mn', managedServiceRoutes);
  app.use('/jobs', jobsRoutes);
  app.use('/knowledge', knowledgeRoutes);
  app.use('/*', invalidRoutes);
  app.use((error, req, res, next) => {
    res
      .status(error.statusCode || 500)
      .json({ message: error.message, data: error.data });
  });
  return app;
};

// Builds a multipart body: each `fields` entry as a text part, each file
// as an `uploadfile` part, the field the upload middleware reads.
const multipart = (fields = {}, files) => {
  const boundary = `routeHarness${Date.now()}`;
  const parts = Object.entries(fields).map(
    ([name, value]) =>
      `--${boundary}\r\n` +
      `Content-Disposition: form-data; name="${name}"\r\n\r\n` +
      `${value}\r\n`
  );
  files.forEach(({ name, type, content }) =>
    parts.push(
      `--${boundary}\r\n` +
        'Content-Disposition: form-data; name="uploadfile"; ' +
        `filename="${name}"\r\n` +
        `Content-Type: ${type}\r\n\r\n` +
        `${content}\r\n`
    )
  );
  parts.push(`--${boundary}--\r\n`);
  return {
    payload: Buffer.from(parts.join('')),
    contentType: `multipart/form-data; boundary=${boundary}`
  };
};

// Sends `body` as JSON, or, when `files` is given, as multipart fields
// alongside the files.
const send = (port, { method, path, body, files, token }) =>
  new Promise((resolve, reject) => {
    let payload;
    let contentType;
    if (files) {
      ({ payload, contentType } = multipart(body, files));
    } else if (body !== undefined) {
      payload = JSON.stringify(body);
      contentType = 'application/json';
    }
    const headers = {};
    if (payload !== undefined) {
      headers['Content-Type'] = contentType;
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
