const express = require('express');
const router = express.Router();
const manageServiceController = require('../controllers/managedServiceController');
const isAuth = require('../middlewares/isAuth');
const { latencyTimer } = require('../middlewares/latencyTimer');

router
  .route('/:appName([^/]*)')
  .get(latencyTimer, manageServiceController.manageServiceRequest)
  .post(isAuth, latencyTimer, manageServiceController.manageServiceRequest)
  .delete(isAuth, latencyTimer, manageServiceController.manageServiceRequest);

module.exports = router;
