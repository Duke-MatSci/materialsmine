const axios = require('axios');
const https = require('https');
const constant = require('../../config/constant');
// const { setInternal } = require('../middlewares/isInternal');
const elasticSearch = require('../utils/elasticSearch');
const { errorWriter, successWriter } = require('../utils/logWriter');
// const { cacheKnowledge } = require('../middlewares/knowledge-cache');
// const { stringifyError } = require('../utils/exit-utils');

const httpsAgent = {
  rejectUnauthorized: false
};

// TODO: Remove after KG migration. Used by the old Whyis KG for auth
// const _createOutboundJwt = (req, res, next) => {
//   const log = req.logger;
//   if (!req.user) {
//     log.info('_createOutboundJwt(): User is unauthorized');
//     return;
//   }

//   const displayName = req.user.displayName;
//   const mail = req.user.email;

//   const jwToken = setInternal(req, {
//     givenName: displayName,
//     mail,
//     isAdmin: req.user?.isAdmin ?? false,
//     sub: req.user._id,
//     sn: displayName
//   });

//   return `token=${jwToken}`;
// };

const ALLOWED_KG_TYPES = new Set(['images', 'charts', 'datasets', 'sparql']);

const _outboundRequest = async (req, next) => {
  const log = req.logger;
  log.info('_outboundRequest(): Function entry');

  if (!req.env.KNOWLEDGE_ADDRESS) {
    return next(
      errorWriter(
        req,
        'Knowledge endpoint address missing',
        '_outboundRequest',
        422
      )
    );
  }

  const query = req?.query;
  const type = query?.type;

  if (!type) {
    return next(
      errorWriter(req, 'Category type is missing', '_outboundRequest', 422)
    );
  }

  if (!ALLOWED_KG_TYPES.has(type)) {
    return next(
      errorWriter(req, 'Invalid category type', '_outboundRequest', 400)
    );
  }

  let url = `${req.env.KNOWLEDGE_ADDRESS}/${constant[type]}`;
  const altMethod = 'get';

  if (query.limit) {
    url = `${url}&limit=${parseInt(query.limit, 10) || 20}`;
  }

  if (query.offset) {
    url = `${url}&offset=${parseInt(query.offset, 10) || 0}`;
  }

  const preparedRequest = {
    method: altMethod ?? req.method,
    httpsAgent: new https.Agent(httpsAgent),
    url
  };

  if (query?.queryString) {
    preparedRequest.params = {
      query: query.queryString
    };
  }

  if (req.isBackendCall || req.query?.responseType === 'json') {
    preparedRequest.headers = {
      accept: 'application/sparql-results+json'
    };
  }

  if (!['get'].includes(preparedRequest.method?.toLowerCase())) {
    // Check if call is not from sparql ui
    if (!req.query.queryString && req.knowlegeGraphPayloadBody) {
      preparedRequest.data = req.knowlegeGraphPayloadBody;
    }

    if (req.outboundCookie) {
      preparedRequest.headers = {
        ...preparedRequest.headers,
        // eslint-disable-next-line quote-props
        Cookie: req.outboundCookie,
        'Content-Type': 'application/ld+json',
        // eslint-disable-next-line quote-props
        accept: 'application/sparql-results+json'
      };
      preparedRequest.withCredentials = 'true';
    }
  }
  try {
    const response = await axios(preparedRequest);
    return {
      type,
      data: response?.data
    };
  } catch (err) {
    log.error(`_outboundRequest(): ${err.status || 500} - ${err}`);
    throw err;
  }
};

exports.outboundRequest = async (req, next) => {
  const log = req.logger;
  log.info('outboundRequest(): Function entry');
  try {
    return _outboundRequest(req, next);
  } catch (err) {
    log.error(`outboundRequest(): ${err.status || 500} - ${err}`);
    throw err;
  }
};

/**
 * getKnowledge - Retrieves data from the KG
 * @param {*} req
 * @param {*} res
 * @param {*} next
 * @returns {*} response
 */
exports.getFacetValues = async (req, res, next) => {
  const log = req.logger;
  log.info('getFacetValues(): Function entry');
  try {
    const response = await _outboundRequest(req, next);
    successWriter(req, { message: 'success' }, 'getFacetValues');
    return res.status(200).json({
      response
    });
  } catch (err) {
    next(errorWriter(req, err, 'getFacetValues'));
  }
};

/**
 * getKnowledge - Retrieves data from the KG
 * @param {*} req
 * @param {*} res
 * @param {*} next
 * @returns {*} response
 */
exports.getKnowledge = async (req, res, next) => {
  try {
    successWriter(
      req,
      { message: 'Fetched graph successfully!' },
      'getKnowledge'
    );
    return res.status(200).json({
      message: 'Fetched graph successfully!'
    });
  } catch (err) {
    next(errorWriter(req, err, 'getKnowledge'));
  }
};

/**
 * getSparql - Retrieves data from the KG via SPARQL query
 * @param {*} req
 * @param {*} res
 * @param {*} next
 * @returns {*} response.data
 */
const FORBIDDEN_SPARQL = /\bSERVICE\s*<[^>]*>/i;
const SPARQL_WRITE_OPS = /^\s*(INSERT|DELETE|LOAD|CLEAR|DROP|CREATE|COPY|MOVE|ADD)\b/im;

exports.getSparql = async (req, res, next) => {
  const log = req.logger;
  log.info('getSparql(): Function entry');
  try {
    const query = req.query.query || req.body.query;
    if (!query) {
      return next(
        errorWriter(req, 'Missing query in request', 'getSparql', 422)
      );
    }

    if (typeof query !== 'string' || query.length > 50000) {
      return next(
        errorWriter(req, 'Invalid or oversized query', 'getSparql', 400)
      );
    }

    if (FORBIDDEN_SPARQL.test(query)) {
      return next(
        errorWriter(req, 'SERVICE federation is not allowed', 'getSparql', 403)
      );
    }

    if (SPARQL_WRITE_OPS.test(query)) {
      return next(
        errorWriter(req, 'Write operations are not allowed on the query endpoint', 'getSparql', 403)
      );
    }

    const FUSEKI_URL = `${req.env.FUSEKI_BASE_URL}/${req.env.FUSEKI_DATASET}/sparql`;
    const response = await axios.post(
      FUSEKI_URL,
      new URLSearchParams({ query }).toString(),
      {
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
          Accept: 'application/sparql-results+json'
        },
        auth: {
          username: req.env.FUSEKI_USER,
          password: req.env.FUSEKI_PWD
        }
      }
    );

    return res.status(200).json(response?.data);

    /**
     * 25th January, 2026
     * Continue supporting queries relying on legacy Whyis KG cache during migration; new KG system bypasses existing cache logic.
     * Commenting codes below this line:
     */
    //  const whyisPath = req.query.whyisPath;
    // req.query.queryString = req.body.query ?? req.query.query;
    // req.query.uri = `${req.env.KNOWLEDGE_ADDRESS}/${constant.sparql}`;

    // if (whyisPath) {
    //   // Append whyis paths before making a request call
    //   req.query.uri = `${req.env.KNOWLEDGE_ADDRESS}/${whyisPath}`;

    //   // The request body returns an array
    //   req.knowlegeGraphPayloadBody = req.body;

    //   const cookieValue = _createOutboundJwt(req, res, next);
    //   if (cookieValue) {
    //     req.outboundCookie = cookieValue;
    //   }
    // }

    // successWriter(req, { message: 'sending request' }, 'getSparql');
    // const response = await _outboundRequest(req, next);

    // successWriter(req, { message: 'success' }, 'getSparql');

    // // Caching starts...
    // if (response.data?.results?.bindings.length) {
    //   await cacheKnowledge(req, res, next, response?.data);
    // } else {
    //   log.info(
    //     `getSparql = () => Empty knowledge response (${stringifyError(
    //       response.data?.results
    //     )})`
    //   );
    // }
    // if (req.isBackendCall) return response?.data;

    // return res.status(200).json({ ...response?.data });
  } catch (err) {
    next(errorWriter(req, err, 'getSparql'));
  }
};

/**
 * Load chart gallery from elastic function
 * @param {*} req
 * @param {*} res
 * @param {*} next
 * @returns {*} response
 */
exports.getAllCharts = async (req, res, next) => {
  const page = parseInt(req?.query?.page) || 1;
  const pageSize = parseInt(req?.query?.pageSize) || 10;

  try {
    const response = await elasticSearch.loadAllCharts(req, page, pageSize);
    successWriter(req, { message: 'success' }, 'getAllCharts');
    return res.status(200).json({
      data: response?.data?.hits?.hits,
      total: response?.data?.hits?.total?.value || 0
    });
  } catch (err) {
    next(errorWriter(req, err, 'getAllCharts'));
  }
};

/**
 * Load dataset gallery from elastic function
 * @param {*} req
 * @param {*} res
 * @param {*} next
 * @returns {*} response
 */
exports.getAllDatasets = async (req, res, next) => {
  const page = parseInt(req?.query?.page) || 1;
  const pageSize = parseInt(req?.query?.pageSize) || 10;

  try {
    const response = await elasticSearch.loadAllDatasets(req, page, pageSize);
    successWriter(req, { message: 'success' }, 'getAllDatasets');
    return res.status(200).json({
      data: response?.data?.hits?.hits || [],
      total: response?.data?.hits?.total?.value || 0
    });
  } catch (err) {
    next(errorWriter(req, err, 'getAllDatasets'));
  }
};

/**
 * Load images from knowledge graph
 * @param {*} req
 * @param {*} res
 * @param {*} next
 * @returns {*} response
 */
exports.getInstanceFromKnowledgeGraph = async (req, res, next) => {
  try {
    const uri = req.query?.uri;
    if (!uri || typeof uri !== 'string') {
      return next(
        errorWriter(req, 'Missing uri parameter', 'getInstanceFromKnowledgeGraph', 400)
      );
    }

    if (!/^https?:\/\//i.test(uri)) {
      return next(
        errorWriter(req, 'Invalid uri parameter', 'getInstanceFromKnowledgeGraph', 400)
      );
    }

    const view = req.query?.view;
    const params = { uri };
    if (view && /^[a-zA-Z_-]+$/.test(view)) {
      params.view = view;
    }

    return axios
      .get(`${req.env.KNOWLEDGE_ADDRESS}/about`, {
        params,
        responseType: 'arraybuffer'
      })
      .then((response) => {
        res.set({
          'Content-Type': response.headers['content-type'],
          'Content-Length': response.data.length
        });
        res.send(response.data);
      })
      .catch((err) => next(errorWriter(req, err, 'getInstanceFromKnowledgeGraph')));
  } catch (err) {
    next(errorWriter(req, err, 'getInstanceFromKnowledgeGraph'));
  }
};

exports.getDoiInfo = async (req, res, next) => {
  const { logger, params } = req;
  logger.info('_getDoiInfo(): Function entry');
  try {
    const { doi } = params;
    req.query.uri = `${constant.doiApi}${doi}`;
    const response = await _outboundRequest(req, next);
    successWriter(req, { message: 'success' }, 'getDoiInfo');

    const responseData = response?.data?.message;

    const filtered = Object.keys(responseData)
      .filter((key) => constant.doiFields.includes(key))
      .reduce((obj, key) => {
        obj[key] = responseData[key];
        return obj;
      }, {});

    return res.status(200).json({ ...filtered });
  } catch (err) {
    next(errorWriter(req, err, 'getDoiInfo'));
  }
};

exports.searchRor = async (req, res, next) => {
  const { logger } = req;
  logger.info('_searchRor(): Function entry');
  try {
    if (req?.query?.query) {
      const term = req.query.query;
      req.query.uri = `${constant.rorApi}?query=${encodeURI(term)}`;
    } else if (req?.query?.id) {
      const term = req.query.id;
      req.query.uri = `${constant.rorApi}/${encodeURI(term)}`;
    } else throw new Error('Missing search value');

    const response = await _outboundRequest(req, next);
    successWriter(req, { message: 'success' }, 'searchRor');

    const responseData = response?.data?.items ?? [response?.data];
    const filtered = responseData.map((item) => {
      return Object.keys(item)
        .filter((key) => constant.rorFields.includes(key))
        .reduce((obj, key) => {
          obj[key] = item[key];
          return obj;
        }, {});
    });
    return res.status(200).json(filtered);
  } catch (err) {
    next(errorWriter(req, err, 'searchRor'));
  }
};
