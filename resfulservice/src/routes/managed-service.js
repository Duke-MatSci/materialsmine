const express = require('express');
const router = express.Router();
const manageServiceController = require('../controllers/managedServiceController');
const isAuth = require('../middlewares/isAuth');
const isAdmin = require('../middlewares/isAdmin');
const { managedServiceDBCall } = require('../middlewares/validations');
const { latencyTimer } = require('../middlewares/latencyTimer');

router
  .route('/chemprops/init')
  .post(isAuth, isAdmin, latencyTimer, manageServiceController.chemPropsSeed);

router
  .route('/:appName([^/]*)')
  .get(latencyTimer, manageServiceController.manageServiceRequest)
  .post(isAuth, latencyTimer, manageServiceController.manageServiceRequest)
  .delete(isAuth, latencyTimer, manageServiceController.manageServiceRequest);

router
  .route('/db/:collectionName')
  .post(managedServiceDBCall, latencyTimer, manageServiceController.dbRequest);

module.exports = router;
