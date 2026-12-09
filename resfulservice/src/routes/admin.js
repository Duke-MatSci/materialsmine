const express = require('express');
const router = express.Router();
const AdminController = require('../controllers/adminController');
const loginController = require('../controllers/loginController');
const isAuth = require('../middlewares/isAuth');
const { validateIsAdmin } = require('../middlewares/validations');
const { latencyTimer } = require('../middlewares/latencyTimer');

router
  .route('/populate-datasets-properties')
  .get(AdminController.getDatasetProperties)
  .post(isAuth, validateIsAdmin, AdminController.populateDatasetProperties);

router
  .route('/populate-datasets')
  .post(isAuth, validateIsAdmin, AdminController.populateDatasetIds);

router
  .route('/es')
  .get(isAuth, validateIsAdmin, AdminController.pingElasticSearch)
  .post(isAuth, validateIsAdmin, AdminController.initializeElasticSearch)
  .put(isAuth, validateIsAdmin, AdminController.loadElasticSearch)
  .delete(isAuth, validateIsAdmin, AdminController.loadElasticSearch);

router
  .route('/es/delete-index/:type')
  .delete(isAuth, validateIsAdmin, AdminController.deleteElasticSearchIndex);

router.route('/store').get(AdminController.loadObjectStore);

router
  .route('/deployment/tags')
  .get(isAuth, latencyTimer, AdminController.deploymentTags);

router
  .route('/deployment/general')
  .post(isAuth, validateIsAdmin, latencyTimer, AdminController.generalDeployment);

router
  .route('/deployment/ontology')
  .post(isAuth, validateIsAdmin, latencyTimer, AdminController.ontologyDeployment);

router
  .route('/deployment/status/:deploymentType')
  .get(isAuth, latencyTimer, AdminController.deploymentStatus);

// Note: Not in use. Deprecated for authService.js route.
router.route('/login').post(loginController.login);
module.exports = router;
