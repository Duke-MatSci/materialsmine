const axios = require('axios');
const fs = require('fs');
const { v4: uuidv4 } = require('uuid');
const XLSX = require('xlsx');
const { errorWriter } = require('../utils/logWriter');
const {
  ManagedServiceRegister,
  MGD_SVC_ERR_CODE,
  userRoles
} = require('../../config/constant');

const ADMIN_ONLY_SERVICES = new Set([
  'validate-ontology',
  'inference-status',
  'delete-nanopub'
]);
const { signToken } = require('../utils/jwtService');
const latency = require('../middlewares/latencyTimer');
// const { parseXmlAndExtractTables } = require('../utils/iterator');
const CuratedSamples = require('../models/curatedSamples');
const { loadViscoelasticPropPipeline } = require('../pipelines/xml-pipeline');
const path = require('path');

/**
 * getDynamfitChartData - Retrieves dynamfit chart data
 * @param {*} req
 * @param {*} res
 * @param {*} next
 * @returns {*} response
 */
exports.manageServiceRequest = async (req, res, next) => {
  const { logger, params } = req;
  const [appName, controlId] = params.appName?.split('/');
  logger.info(':::manageServiceRequest Function Entry');
  const reqId = uuidv4();
  try {
    if (!ManagedServiceRegister[appName]) {
      return next(
        errorWriter(
          req,
          `${
            appName[0].toUpperCase() + appName.slice(1)
          } service not available`,
          'manageServiceRequest',
          422
        )
      );
    }

    const isAdminOnly = ADMIN_ONLY_SERVICES.has(appName) ||
      (appName === 'ontology' && req.method !== 'GET');
    if (isAdminOnly) {
      if (!req.user) {
        return next(
          errorWriter(req, 'Not authenticated', 'manageServiceRequest', 401)
        );
      }
      if (req.user.roles !== userRoles.isAdmin) {
        return next(
          errorWriter(req, 'Admin access required', 'manageServiceRequest', 403)
        );
      }
    }

    if (appName === 'loadxml' && req.method !== 'POST') {
      return next(
        errorWriter(req, 'loadxml requires POST', 'manageServiceRequest', 405)
      );
    }

    if (controlId && !/^[a-zA-Z0-9_'-]+$/.test(controlId)) {
      return next(
        errorWriter(req, 'Invalid resource identifier', 'manageServiceRequest', 400)
      );
    }

    req.reqId = reqId;
    const basePath = `${req.env?.MANAGED_SERVICE_ADDRESS}${ManagedServiceRegister[appName === 'loadxml' ? 'tri-ve' : appName]}`;
    if (appName === 'loadxml') {
      req.url = basePath;
    } else if (!controlId) {
      req.url = basePath;
    } else {
      req.url = `${basePath}${controlId}`;
    }
    return await _managedServiceCall(req, res);
  } catch (error) {
    if (req.isBackendCall) throw error;
    const statusCode = error?.response?.status ?? 500;
    next(
      errorWriter(
        req,
        `${
          error?.response?.data?.message ??
          error?.message ??
          'This response indicates an unexpected server-side issue'
        }`,
        'manageServiceRequest',
        statusCode
      )
    );
  }
};

const _managedServiceCall = async (req, res) => {
  const {
    reqId,
    url,
    body,
    params: { appName },
    method = 'post',
    logger
  } = req;
  req.timer = '1m';
  const token = signToken(req, { reqId });

  // Check if user wants to use our sample file
  let reqBody = body;
  if (body.useSample) {
    // overwrite req.body.file_name with test file
    const { useSample, ...remainingBody } = body;
    reqBody = remainingBody;
    reqBody.file_name = req.env.DYNAMFIT_TEST_FILE;
  }

  if (appName === 'loadxml') {
    const { id, domain, index, ...remainingBody } = body;
    logger.info('_handleLoadXml: Function entry');

    if (!id || !domain || typeof index !== 'number') {
      return res.status(400).json({
        message:
          'Request body must include "title", "property", "table", and "index" (number)'
      });
    }
    // if (!title || !property || !table || typeof index !== 'number') {
    //   return res.status(400).json({
    //     message:
    //       'Request body must include "title", "property", "table", and "index" (number)'
    //   });
    // }

    // const result = await xmlData.findOne({ title });
    // if (!result || !result.xml_str) {
    //   return res.status(404).json({ message: 'No XML data found for title' });
    // }

    // const contains = await parseXmlAndExtractTables(result.xml_str, true);

    // // Apply filtering based on index
    // let filteredData = [];
    // if (index !== undefined && Array.isArray(contains)) {
    //   filteredData = contains[index] || [];
    // }

    // // Filter by property and table
    // if (property && table && filteredData.tables) {
    //   filteredData.tables = filteredData.tables.filter(
    //     (t) => t.name === table && t.properties?.includes(property)
    //   );
    // }

    // if (!filteredData.rows?.length === 0) {
    //   throw new Error('No data found for the given property and table');
    // }

    // // Convert JSON data to a worksheet
    // const worksheet = XLSX.utils.json_to_sheet(filteredData.rows);
    // // Convert the worksheet to CSV format
    // const csv = XLSX.utils.sheet_to_csv(worksheet);

    // // Generate a dynamic filename using a UUID
    // const fileName = `${filteredData.table || uuidv4()}.csv`;

    // // Set response headers for file download
    // res.setHeader('Content-Type', 'text/csv');
    // res.setHeader('Content-Disposition', `attachment; filename="${fileName}"`);

    const outputDir = '/app/mm_files/';
    if (!fs.existsSync(outputDir)) {
      fs.mkdirSync(outputDir, { recursive: true });
    }

    const fileName = `${id}_${index}.csv`;
    const filePath = path.join(outputDir, fileName);

    // Skip if file exists
    if (fs.existsSync(filePath)) {
      logger.notice(`⚠️ File already exists: ${fileName}, skipping.`);
    } else {
      const data = await CuratedSamples.aggregate(
        loadViscoelasticPropPipeline({ id, includeRows: true })
      );

      if (!data) {
        throw new Error('No data found for the given ID');
      }

      const containsItem = data[0]?.xmls[0]?.contains[index];
      if (!containsItem) {
        throw new Error('No data found for the given index');
      }

      // Only extract _text values from columns
      const flattened = containsItem.rows.map((row) =>
        row.column.map((col) => col._text)
      );

      // Convert to worksheet (no headers, just pure data rows)
      const worksheet = XLSX.utils.aoa_to_sheet(flattened);

      // Create a workbook
      const workbook = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(workbook, worksheet, 'Sheet1');

      // Write to CSV
      XLSX.writeFile(workbook, filePath, { bookType: 'csv' });
      logger.info(`New Tri-VE file created: ${filePath}`);
    }
    reqBody = remainingBody;
    reqBody.file_name = fileName;
  }

  const response = await axios.request({
    method,
    url,
    data: reqBody,
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json'
    }
  });

  // mgdsvc = managed services
  logger.info(
    `mgdsvc.${appName} = (${reqId}) => response.status(${response.status})`
  );
  if (response.status === 200) {
    if (response.headers['content-type'] === 'text/yaml; charset=utf-8') {
      res.setHeader('Content-Type', response.headers['content-type']);
      return res.send(response.data);
      // return res.status(200).json({ yamlString: YAML.stringify(yamlString) });
    }
    const errorObj = {};
    if (response.headers.responseid !== reqId) {
      errorObj.error = {
        ...MGD_SVC_ERR_CODE.default,
        email: undefined
      };

      errorObj.systemEmail = req.env?.SYSTEM_EMAIL;
    }
    const output = { ...errorObj, ...response.data, appName };
    if (req.isBackendCall) return output;
    latency.latencyCalculator(res);
    return res.status(200).json(output);
  } else {
    if (req.isBackendCall) return response?.data;
    latency.latencyCalculator(res);
    return res.status(response.status).json(response.data);
  }
};
