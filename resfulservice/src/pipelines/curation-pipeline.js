const {
  Types: { ObjectId }
} = require('mongoose');
const XmlData = require('../models/xmlData');
const { CurationStateSubstitutionMap } = require('../../config/constant');
const escapeRegExp = require('../utils/escapeRegExp');
// const oldXmlAuthorLocation =
//   'content.PolymerNanocomposite.DATA_SOURCE.Citation.CommonFields.Author';
// const newXmlAuthorLocation = 'object.DATA_SOURCE.Citation.CommonFields.Author';

exports.curationSearchQuery = async (input) => {
  const status = input?.filter?.status;
  const param = input?.filter?.param;
  const isNewCuration = input?.filter?.isNewCuration;
  const curationState = input?.filter?.curationState;
  const user = input?.filter?.user;
  const author = input?.filter?.author;
  const escapedParam = param ? escapeRegExp(param.toString()) : null;
  const xmlDataFilter = escapedParam
    ? { title: { $regex: new RegExp(escapedParam, 'gi') } }
    : {};
  const curationSampleFilter = escapedParam
    ? {
        'object.DATA_SOURCE.Citation.CommonFields.Title': {
          $regex: new RegExp(escapedParam, 'gi')
        }
      }
    : {};

  if (curationState) {
    xmlDataFilter.curateState = curationState;
    curationSampleFilter.curationState =
      CurationStateSubstitutionMap[curationState];
  }

  if (author) {
    // xmlDataFilter[oldXmlAuthorLocation] = {
    //   $elemMatch: { $regex: new RegExp(author.toString(), 'gi') }
    // };
    // curationSampleFilter[newXmlAuthorLocation] = {
    //   $elemMatch: { $regex: new RegExp(author.toString(), 'gi') }
    // };
  }

  if (user) {
    xmlDataFilter.iduser = ObjectId.isValid(user) ? ObjectId(user) : user;
    curationSampleFilter.user = ObjectId.isValid(user) ? ObjectId(user) : user;
  }

  const visibleTo = input?.filter?.visibleTo;

  const filter = {};
  const pageNumber = input?.pageNumber ? parseInt(input?.pageNumber, 10) : 1;
  const pageSize = input?.pageSize ? parseInt(input?.pageSize, 10) : 20;
  const skip = (pageNumber - 1) * pageSize;
  if (visibleTo && !user) {
    const uid = ObjectId.isValid(visibleTo) ? ObjectId(visibleTo) : visibleTo;
    filter.$or = [{ status: 'Approved' }, { user: uid }];
  } else if (status) {
    filter.status = status.replace('_', ' ');
  }
  if (typeof isNewCuration === 'boolean') filter.isNewCuration = isNewCuration;

  const data = await XmlData.aggregate([
    { $match: xmlDataFilter },
    { $match: { curateState: { $in: ['Review', 'Completed'] } } },
    {
      $project: {
        id: '$_id',
        title: {
          $cond: {
            if: { $not: { $regexMatch: { input: '$title', regex: /\.xml$/ } } },
            then: { $concat: ['$title', '.xml'] },
            else: '$title'
          }
        },
        sequence: '$dsSeq',
        isNewCuration: { $literal: false },
        status: {
          $cond: [
            { $eq: ['$curateState', 'Completed'] },
            'Approved',
            'Not Approved'
          ]
        },
        user: '$iduser'
      }
    },
    {
      $unionWith: {
        coll: 'curatedsamples',
        pipeline: [
          { $match: curationSampleFilter },
          { $match: { curationState: { $in: ['Review', 'Completed'] } } },
          {
            $project: {
              id: '$_id',
              title: {
                $cond: {
                  if: { $ne: ['$object.Control_ID', null] },
                  then: {
                    $cond: {
                      if: {
                        $regexMatch: {
                          input: '$object.Control_ID',
                          regex: /\.xml$/
                        }
                      },
                      then: '$object.Control_ID',
                      else: { $concat: ['$object.Control_ID', '.xml'] }
                    }
                  },
                  else: '$object.DATA_SOURCE.Citation.CommonFields.Title'
                }
              },
              object: 1,
              isNewCuration: { $literal: true },
              status: {
                $cond: [
                  { $eq: ['$curationState', 'Completed'] },
                  'Approved',
                  'Not Approved'
                ]
              },
              user: 1
            }
          }
        ]
      }
    },
    { $match: filter },
    {
      $facet: {
        count: [{ $count: 'total' }],
        xmlData: [{ $skip: skip }, { $limit: pageSize }]
      }
    },
    {
      $project: {
        count: { $arrayElemAt: ['$count.total', 0] },
        xmlData: 1
      }
    }
  ]);
  const xmlData = data[0]?.xmlData ?? [];
  const count = data[0]?.count ?? 0;
  return { xmlData, count };
};
