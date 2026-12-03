const express = require('express');
const router = express.Router();
const JobsController = require('../controllers/jobs');
const isAuth = require('../middlewares/isAuth');
const isAdmin = require('../middlewares/isAdmin');
const { latencyTimer } = require('../middlewares/latencyTimer');

router
  .route('/xml/adjust-status')
  .post(isAuth, isAdmin, latencyTimer, JobsController.adjustXmlStatus);

module.exports = router;
