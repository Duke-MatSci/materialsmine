const express = require('express');
const router = express.Router();
const AdminController = require('../controllers/adminController');
const loginController = require('../controllers/loginController');
const isAuth = require('../middlewares/isAuth');
const isAdmin = require('../middlewares/isAdmin');
const { latencyTimer } = require('../middlewares/latencyTimer');

router
  .route('/populate-datasets-properties')
  .get(AdminController.getDatasetProperties)
  .post(isAuth, isAdmin, AdminController.populateDatasetProperties);

router
  .route('/populate-datasets')
  .post(isAuth, isAdmin, AdminController.populateDatasetIds);

router
  .route('/es')
  .get(isAuth, isAdmin, AdminController.pingElasticSearch)
  .post(isAuth, isAdmin, AdminController.initializeElasticSearch)
  .put(isAuth, isAdmin, AdminController.loadElasticSearch)
  .delete(isAuth, isAdmin, AdminController.loadElasticSearch);

router
  .route('/es/delete-index/:type')
  .delete(isAuth, isAdmin, AdminController.deleteElasticSearchIndex);

router.route('/store').get(AdminController.loadObjectStore);

router
  .route('/deployment/tags')
  .get(isAuth, isAdmin, latencyTimer, AdminController.deploymentTags);

router
  .route('/deployment/general')
  .post(isAuth, isAdmin, latencyTimer, AdminController.generalDeployment);

router
  .route('/deployment/ontology')
  .post(isAuth, isAdmin, latencyTimer, AdminController.ontologyDeployment);

router
  .route('/deployment/status/:deploymentType')
  .get(isAuth, isAdmin, latencyTimer, AdminController.deploymentStatus);

// Note: Not in use. Deprecated for authService.js route.
router.route('/login').post(loginController.login);
module.exports = router;
