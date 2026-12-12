const fs = require('fs');
const os = require('os');
const path = require('path');
const { PassThrough } = require('stream');
const { expect } = require('chai');
const sinon = require('sinon');
const { logger } = require('../common/utils');
const {
  next,
  mockFSFiles,
  mockBucket,
  mockDataset,
  mockDownloadStream,
  mockEmptyStream,
  mockFindObjectStream
} = require('../mocks');
const FileController = require('../../src/controllers/fileController');
const FsFile = require('../../src/models/fsFiles');
const FileManager = require('../../src/utils/fileManager');
const DatasetFileManager = require('../../src/utils/curation-utility');
const latency = require('../../src/middlewares/latencyTimer');
const minioClient = require('../../src/utils/minio');
const fsFiles = require('../../src/models/fsFiles');
const { SupportedFileTypes } = require('../../config/constant');

describe('File Controller Unit Tests:', function () {
  afterEach(() => sinon.restore());

  const req = {
    logger,
    files: {},
    env: { FILES_DIRECTORY: 'file_directory', MINIO_BUCKET: undefined }
  };

  const res = {
    header: () => {},
    status: () => {},
    json: () => {},
    send: () => {},
    setHeader: () => {},
    sendStatus: sinon.spy()
  };

  context('imageMigration', () => {
    it('should return success when files successful upload', async () => {
      req.params = { imageType: 'charts' };
      const files = [
        [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      ];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ images: files });
      sinon.stub(FileController, 'connectToMongoBucket').returns(mockBucket);
      sinon.stub(latency, 'latencyCalculator').returns(true);
      const result = await FileController.imageMigration(req, res, next);
      expect(result).to.have.property('images');
    });
    it('should return a 500 server error', async function () {
      const nextSpy = sinon.spy();
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returnsThis();
      sinon.stub(FileController, 'connectToMongoBucket').throws();
      await FileController.imageMigration(req, res, nextSpy);
      sinon.assert.calledOnce(nextSpy);
    });
  });

  context('fileContent', () => {
    req.params = { fileId: '001.tiff' };

    it('should successfully stream files from mongo bucket', async () => {
      req.query = { isFileStore: 'false', isStore: 'false' };
      const files = [
        [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      ];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ images: files });
      sinon.stub(FsFile, 'findById').returns(mockFSFiles);
      sinon.stub(FileController, 'connectToMongoBucket').returns(mockBucket);
      sinon.stub(res, 'setHeader').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.fileContent(req, res, next);
      sinon.assert.calledOnce(mockDownloadStream.pipe);
    });

    it('should empty stream files from mongo bucket', async () => {
      req.query = { isFileStore: 'false', isStore: 'false' };
      const files = [
        [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      ];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ images: files });
      sinon
        .stub(FsFile, 'findById')
        .returns({ limit: sinon.stub().returns(null) });
      sinon.stub(FileController, 'connectToMongoBucket').returns(mockBucket);
      sinon.stub(FileController, '_createEmptyStream').returns(mockEmptyStream);
      sinon.stub(res, 'setHeader').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.fileContent(req, res, next);
      sinon.assert.calledOnce(mockEmptyStream.pipe);
    });

    it('should successfully stream file from the file system', async () => {
      req.query = { isFileStore: 'true', isStore: 'false' };
      const files = [
        [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      ];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ images: files });
      sinon
        .stub(FileManager, 'findFile')
        .returns({ fileStream: mockDownloadStream, ext: '.jpeg' });
      sinon.stub(res, 'setHeader').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.fileContent(req, res, next);
      sinon.assert.calledTwice(mockDownloadStream.pipe);
    });

    it('should return empty stream file from the file system', async () => {
      req.query = { isFileStore: 'true', isStore: 'false' };
      const files = [
        [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      ];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ images: files });
      sinon
        .stub(FileManager, 'findFile')
        .returns({ fileStream: null, ext: '.jpeg' });
      sinon.stub(FileController, '_createEmptyStream').returns(mockEmptyStream);
      sinon.stub(res, 'setHeader').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.fileContent(req, res, next);
      sinon.assert.calledTwice(mockEmptyStream.pipe);
    });

    it('should successfully stream file from minio bucket', async () => {
      req.query = { isFileStore: 'false', isStore: 'true' };
      const files = [
        [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      ];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ images: files });
      sinon.stub(minioClient, 'getObject').returns(mockDownloadStream);
      sinon.stub(FileManager, 'getFileExtension').returns('.tiff');
      sinon.stub(res, 'setHeader').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.fileContent(req, res, next);
      sinon.assert.calledThrice(mockDownloadStream.pipe);
    });

    it('should return empty stream file from minio bucket', async () => {
      req.query = { isFileStore: 'false', isStore: 'true' };
      const files = [
        [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      ];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ images: files });
      sinon.stub(minioClient, 'getObject').returns(null);
      sinon.stub(FileController, '_createEmptyStream').returns(mockEmptyStream);
      sinon.stub(res, 'setHeader').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.fileContent(req, res, next);
      sinon.assert.calledThrice(mockEmptyStream.pipe);
    });

    it('should return a 500 server error', async function () {
      const nextSpy = sinon.spy();
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returnsThis();
      sinon.stub(FileController, 'connectToMongoBucket').throws();
      await FileController.fileContent(req, res, nextSpy);
      sinon.assert.calledOnce(nextSpy);
    });
  });

  context('fileContent download headers and missing files', () => {
    let filesDirectory;

    before(() => {
      filesDirectory = fs.mkdtempSync(path.join(os.tmpdir(), 'mm-download-'));
    });

    after(() => {
      fs.rmSync(filesDirectory, { recursive: true, force: true });
    });

    // Fresh req/res/next per call so the shared fixtures above stay untouched.
    const makeReq = (fileId, query) => ({
      logger,
      env: { FILES_DIRECTORY: filesDirectory },
      params: { fileId },
      query
    });

    const makeRes = () => {
      const res = new PassThrough();
      res.headers = {};
      const record = (name, value) => {
        res.headers[String(name).toLowerCase()] = value;
        return res;
      };
      res.setHeader = sinon.spy(record);
      res.set = sinon.spy(record);
      res.header = sinon.spy(record);
      res.get = (name) => res.headers[String(name).toLowerCase()];
      res.status = sinon.stub().returns(res);
      res.json = sinon.stub().returns(res);
      res.send = sinon.stub().returns(res);
      res.resume();
      return res;
    };

    const fakeStream = () => ({ pipe: sinon.spy() });

    const s3Error = (code, message) =>
      Object.assign(new Error(message), { name: 'S3Error', code });

    const downloadFromDisk = async (fileId) => {
      fs.writeFileSync(path.join(filesDirectory, fileId), 'content');
      const res = makeRes();
      const nextSpy = sinon.spy();
      await FileController.fileContent(
        makeReq(fileId, { isFileStore: 'true' }),
        res,
        nextSpy
      );
      return { res, nextSpy };
    };

    // Each call resolves a new stream, as the real client does per request.
    const stubMinioObjects = () =>
      sinon.stub(minioClient, 'getObject').callsFake(async () => fakeStream());

    const downloadFromMinio = async (fileId) => {
      const res = makeRes();
      const nextSpy = sinon.spy();
      await FileController.fileContent(
        makeReq(fileId, { isStore: 'true' }),
        res,
        nextSpy
      );
      return { res, nextSpy };
    };

    beforeEach(() => {
      sinon.stub(latency, 'latencyCalculator').returns(true);
    });

    const pinned = {
      txt: 'text/plain',
      webp: 'image/webp',
      zip: 'application/zip'
    };

    Object.entries(pinned).forEach(([ext, mime]) => {
      it(`sends Content-Type ${mime} for a .${ext} file from disk`, async () => {
        const { res, nextSpy } = await downloadFromDisk(`report.${ext}`);
        sinon.assert.notCalled(nextSpy);
        expect(res.get('Content-Type')).to.equal(mime);
      });

      it(`sends Content-Type ${mime} for a .${ext} object from minio`, async () => {
        stubMinioObjects();
        const { res, nextSpy } = await downloadFromMinio(`report.${ext}`);
        sinon.assert.notCalled(nextSpy);
        expect(res.get('Content-Type')).to.equal(mime);
      });
    });

    it('sends a non-empty Content-Type for every supported extension from disk', async () => {
      const missing = [];
      for (const ext of new Set(SupportedFileTypes)) {
        const { res, nextSpy } = await downloadFromDisk(`every.${ext}`);
        const type = res.get('Content-Type');
        if (nextSpy.called || typeof type !== 'string' || !type) {
          missing.push(ext);
        }
      }
      expect(missing).to.deep.equal([]);
    });

    it('sends a non-empty Content-Type for every supported extension from minio', async () => {
      const missing = [];
      stubMinioObjects();
      for (const ext of new Set(SupportedFileTypes)) {
        const { res, nextSpy } = await downloadFromMinio(`every.${ext}`);
        const type = res.get('Content-Type');
        if (nextSpy.called || typeof type !== 'string' || !type) {
          missing.push(ext);
        }
      }
      expect(missing).to.deep.equal([]);
    });

    // Headers these extensions get today; .xls is deliberately left unpinned.
    const unchanged = {
      csv: 'text/csv',
      png: 'image/png',
      jpg: 'image/jpg',
      jpeg: 'image/jpeg',
      tiff: 'image/tiff',
      tif: 'image/tif',
      xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      tsv: 'text/tab-separated-values'
    };

    it('keeps the Content-Type already sent for other extensions on both branches', async () => {
      stubMinioObjects();
      const sent = { disk: {}, minio: {} };
      for (const ext of Object.keys(unchanged)) {
        sent.disk[ext] = (await downloadFromDisk(`kept.${ext}`)).res.get('Content-Type');
        sent.minio[ext] = (await downloadFromMinio(`kept.${ext}`)).res.get('Content-Type');
      }
      expect(sent).to.deep.equal({ disk: unchanged, minio: unchanged });
    });

    it('sends application/octet-stream for an extensionless minio object', async () => {
      stubMinioObjects();
      const { res, nextSpy } = await downloadFromMinio('png');
      sinon.assert.notCalled(nextSpy);
      expect(res.get('Content-Type')).to.equal('application/octet-stream');
    });

    ['NoSuchKey', 'NotFound'].forEach((code) => {
      it(`passes a 404 to next when minio rejects with ${code}`, async () => {
        sinon
          .stub(minioClient, 'getObject')
          .rejects(s3Error(code, 'The specified key does not exist.'));
        const nextSpy = sinon.spy();
        await FileController.fileContent(
          makeReq('deleted.png', { isStore: 'true' }),
          makeRes(),
          nextSpy
        );
        sinon.assert.calledOnce(nextSpy);
        expect(nextSpy.firstCall.args[0].statusCode).to.equal(404);
      });
    });

    it('passes a 500 to next when minio rejects for a reason other than a missing object', async () => {
      sinon
        .stub(minioClient, 'getObject')
        .rejects(s3Error('NoSuchBucket', 'The specified bucket does not exist'));
      const nextSpy = sinon.spy();
      await FileController.fileContent(
        makeReq('present.png', { isStore: 'true' }),
        makeRes(),
        nextSpy
      );
      sinon.assert.calledOnce(nextSpy);
      expect(nextSpy.firstCall.args[0].statusCode).to.equal(500);
    });

    it('passes a 404 to next when the file is not on disk', async () => {
      const nextSpy = sinon.spy();
      await FileController.fileContent(
        makeReq('absent.csv', { isFileStore: 'true' }),
        makeRes(),
        nextSpy
      );
      sinon.assert.calledOnce(nextSpy);
      expect(nextSpy.firstCall.args[0].statusCode).to.equal(404);
    });
  });

  context('uploadFile', () => {
    it('should return success when files successfully upload', async () => {
      req.files = {
        uploadfile: [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      };
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ files: req.files.uploadfile });
      sinon.stub(latency, 'latencyCalculator').returns(true);

      const result = await FileController.uploadFile(req, res, next);

      expect(result).to.have.property('files');
    });
    it('should return a 500 server error', async function () {
      const nextSpy = sinon.spy();
      req.files = {
        uploadfile: [{ path: '/images/cat.png' }, { path: '/images/dog.png' }]
      };
      sinon.stub(res, 'status').throws();
      // sinon.stub(res, 'json').returns({ data: response.data.hits });

      await FileController.uploadFile(req, res, nextSpy);
      sinon.assert.calledOnce(nextSpy);
    });
  });

  context('deleteFile', () => {
    it('should delete a file from both file system and minio', async () => {
      req.params = {
        fileId:
          '/api/files/zany_cheetah_sunshine-2024-06-24T09:20:03.429Z-homedashboard1.png?isStore=true'
      };
      sinon.stub(minioClient, 'removeObject').returns(true);
      sinon.stub(FileManager, 'deleteFile').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.deleteFile(req, res, next);
      sinon.assert.calledOnce(res.sendStatus);
    });

    it('should delete a from mongo database', async () => {
      req.params.fileId = '638dd8e9af9d478e0136ffcb';
      sinon.stub(fsFiles, 'findByIdAndDelete').resolves(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      await FileController.deleteFile(req, res, next);
      sinon.assert.calledTwice(res.sendStatus);
    });

    it('should return a 500 server error when deleting a file', async function () {
      req.params.fileId =
        '/api/files/zany_cheetah_sunshine-2024-06-24T09:20:03.429Z-homedashboard1.png?isStore=true';
      const nextSpy = sinon.spy();
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returnsThis();
      sinon.stub(minioClient, 'removeObject').throws();
      await FileController.deleteFile(req, res, nextSpy);
      sinon.assert.calledOnce(nextSpy);
    });
  });

  context('getMetamineFileNames', () => {
    it('should find metamine filenames from minio', async () => {
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(minioClient, 'listObjects').returns(mockFindObjectStream);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      FileController.getMetamineFileNames(req, res, next);
      sinon.assert.called(mockFindObjectStream.on);
    });

    it('should return a 500 server error when searching for metamine filename', async function () {
      const nextSpy = sinon.spy();
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returnsThis();
      sinon.stub(minioClient, 'listObjects').throws();
      await FileController.getMetamineFileNames(req, res, nextSpy);
      sinon.assert.calledOnce(nextSpy);
    });
  });

  context('fetchMetamineDatasets', () => {
    it.skip('should return the metamine json data', async () => {
      req.params = { fileName: 'freeform_2d_sample.csv' };
      // const files = [[{ path: '/images/cat.png'}, { path: '/images/dog.png'}]];
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returns({ fetchedData: mockDataset });
      sinon.stub(DatasetFileManager, 'parseCSV').returns(mockDataset);
      sinon.stub(minioClient, 'getObject').returns(mockDownloadStream);
      sinon.stub(res, 'setHeader').returns(true);
      sinon.stub(latency, 'latencyCalculator').returns(true);

      const result = await FileController.fetchMetamineDatasets(req, res, next);
      expect(result).to.have.property('fetchedData');
    });
    it('should return an error if file does not exist', async () => {
      req.params = { fileName: 'freeform_2d_sample.csv' };
      sinon.stub(res, 'status').returnsThis();
      sinon.stub(res, 'json').returnsThis();
      sinon.stub(latency, 'latencyCalculator').returns(true);
      sinon.stub(minioClient, 'getObject').returns(null);

      const result = await FileController.fetchMetamineDatasets(req, res, next);
      expect(result).to.have.property('message');
    });
  });
});
