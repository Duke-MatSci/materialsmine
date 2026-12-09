const express = require('express');
const router = express.Router();
const manageServiceController = require('../controllers/managedServiceController');
const isAuth = require('../middlewares/isAuth');
const { validateIsAdmin } = require('../middlewares/validations');
const { latencyTimer } = require('../middlewares/latencyTimer');

router
  .route('/:appName([^/]*)')
  .get(latencyTimer, manageServiceController.manageServiceRequest)
  .post(isAuth, latencyTimer, manageServiceController.manageServiceRequest)
  .delete(isAuth, validateIsAdmin, latencyTimer, manageServiceController.manageServiceRequest);

module.exports = router;
