const express = require('express');
const router = express.Router();
const pixelatedController = require('../controllers/pixelatedController');
const isAuth = require('../middlewares/isAuth');
const isAdmin = require('../middlewares/isAdmin');

router.route('/')
  .post(isAuth, isAdmin, pixelatedController.uploadPixelData)
  .put(isAuth, isAdmin, pixelatedController.updatePixelData);

module.exports = router;
