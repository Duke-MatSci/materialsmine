'use strict';

const { expect } = require('chai');
const sinon = require('sinon');
const { transformXmlToNanopub } = require('../../src/utils/curation-builder');

const quietLogger = { info() {}, warn() {}, error() {}, debug() {} };
const OBJECT_TEXT = '[object Object]';

// One parsed XML record with a value-type field at every builder site that
// writes a value or unit. Each field has its own value, or for a unit-only
// field its own unit text, so its node can be found by that alone.
// attach(name) gives the extra keys (comment, description) of field name.
// Returns the record and its fields: { name, group, value?, unit? }.
function everyFieldXml(attach) {
  const sites = [];
  let next = 1001;
  const field = (group) => (name, { unit = 'nm', value = true } = {}) => {
    const site = { name: `${group} ${name}`, group };
    if (value) site.value = next++;
    else site.unit = unit;
    sites.push(site);
    return {
      ...(value && { value: String(site.value) }),
      ...(unit && { unit }),
      ...attach(site.name)
    };
  };
  const fraction = (group) => (name) => {
    const site = { name: `${group} ${name}`, group, value: next++ };
    sites.push(site);
    return {
      value: String(site.value),
      source: 'reported',
      ...attach(site.name)
    };
  };

  const matrix = field('matrix');
  const proc = field('processing');
  const ext = field('extrusion');
  const comp = fraction('filler composition');
  const filler = field('filler component');
  const thermal = field('thermal');
  const mech = field('mechanical');

  const scalars = (make, prefix, keys) =>
    Object.fromEntries(keys.map((k) => [k, make(`${prefix}${k}`)]));
  const both = (prefix) => ({
    ExtrusionTemperature: ext(`${prefix}ExtrusionTemperature`),
    ResidenceTime: ext(`${prefix}ResidenceTime`),
    ScrewDiameter: ext(`${prefix}ScrewDiameter`),
    DieDiameter: ext(`${prefix}DieDiameter`),
    RotationSpeed: ext(`${prefix}RotationSpeed`)
  });
  const fracture = (group) =>
    scalars(mech, `FractureToughness ${group} `, [
      'strainRate',
      'FractureEnergy'
    ]);

  const xml = {
    PolymerNanocomposite: {
      ID: 'comments-1',
      MATERIALS: {
        Matrix: {
          MatrixComponent: {
            ChemicalName: 'epoxy',
            MolecularWeight: [
              matrix('MolecularWeight 1'),
              matrix('MolecularWeight 2')
            ],
            Density: matrix('Density'),
            Viscosity: matrix('Viscosity'),
            Additive: { Additive: 'stabilizer', Amount: matrix('Additive') }
          },
          MatrixProcessing: {
            ChooseParameter: [
              {
                Curing: {
                  Temperature: proc('Curing Temperature'),
                  Time: proc('Curing Time'),
                  Pressure: proc('Curing Pressure')
                }
              },
              { Heating: { Temperature: proc('Heating Temperature') } },
              { Cooling: { Temperature: proc('Cooling Temperature') } },
              {
                'Drying-Evaporation': {
                  Time: proc('Drying-Evaporation Time')
                }
              },
              {
                Molding: {
                  MoldingMode: 'hot pressing',
                  MoldingInfo: { Pressure: proc('MoldingInfo Pressure') }
                }
              },
              { Additive: { Additive: 'a', Amount: proc('Additive Amount') } },
              {
                Solvent: {
                  SolventName: 'water',
                  SolventAmount: proc('SolventAmount')
                }
              },
              {
                Mixing: {
                  RPM: proc('Mixing RPM'),
                  Time: proc('Mixing Time'),
                  Temperature: proc('Mixing Temperature')
                }
              },
              {
                Extrusion: {
                  SingleScrewExtrusion: {
                    ...both('single '),
                    RadialFlightClearance: ext('single RadialFlightClearance'),
                    ...scalars(ext, 'single ', [
                      'InnerBarrelDiameter',
                      'ScrewLength',
                      'FlightWidth',
                      'ChannelDepth',
                      'ScrewLead',
                      'ScrewChannelWidth',
                      'BarrelTemperature'
                    ])
                  }
                }
              }
            ]
          }
        },
        Filler: {
          FillerComponent: {
            ChemicalName: 'silica',
            Density: filler('Density'),
            SphericalParticleDiameter: [
              filler('SphericalParticleDiameter 1'),
              filler('SphericalParticleDiameter 2')
            ],
            SurfaceArea: {
              specific: filler('SurfaceArea specific', {
                value: false,
                unit: 'm2/g'
              }),
              total: filler('SurfaceArea total', { unit: null })
            },
            ParticleAspectRatio: filler('ParticleAspectRatio', { unit: null }),
            NonSphericalShape: {
              Width: filler('NonSphericalShape Width'),
              Length: filler('NonSphericalShape Length'),
              Depth: filler('NonSphericalShape Depth', {
                value: false,
                unit: 'um'
              })
            },
            ParticleSurfaceTreatment: {
              ChemicalName: 'silane',
              Density: filler('ParticleSurfaceTreatment Density'),
              GraftDensity: filler('ParticleSurfaceTreatment GraftDensity'),
              MolecularWeight: filler(
                'ParticleSurfaceTreatment MolecularWeight'
              )
            }
          },
          FillerComposition: {
            Constituent: 'silica',
            Fraction: {
              Mass: comp('Fraction Mass'),
              Volume: comp('Fraction Volume')
            },
            NonAgglomerateFraction: {
              Mass: comp('NonAgglomerateFraction Mass'),
              Volume: comp('NonAgglomerateFraction Volume')
            },
            AgglomerateFraction: {
              Mass: comp('AgglomerateFraction Mass'),
              Volume: comp('AgglomerateFraction Volume')
            }
          }
        }
      },
      PROCESSING: {
        MeltMixing: {
          ChooseParameter: {
            Extrusion: {
              TwinScrewExtrusion: {
                ...both('twin '),
                FlightClearance: ext('twin FlightClearance'),
                ScrewChannelDiameter: ext('twin ScrewChannelDiameter'),
                HeatingZone: [
                  {
                    barrelTemperature: ext('HeatingZone 1 barrelTemperature'),
                    lengthOfHeatingZone: ext(
                      'HeatingZone 1 lengthOfHeatingZone'
                    )
                  },
                  {
                    barrelTemperature: ext('HeatingZone 2 barrelTemperature')
                  }
                ],
                Output: [
                  scalars(ext, 'Output 1 ', [
                    'MeltTemperature',
                    'PressureAtDie',
                    'Torque',
                    'Amperage',
                    'Voltage',
                    'Power',
                    'ThroughPut',
                    'ResidenceTime'
                  ]),
                  { MeltTemperature: ext('Output 2 MeltTemperature') }
                ]
              }
            }
          }
        }
      },
      PROPERTIES: {
        Thermal: {
          GlassTransitionTemperature: [
            thermal('GlassTransitionTemperature 1'),
            thermal('GlassTransitionTemperature 2')
          ],
          ...scalars(thermal, '', [
            'HeatOfCrystallization',
            'CrystalizationTemperature',
            'HeatOfFusion',
            'DSC_Profile',
            'ThermalDecompositionTemperature',
            'LC_PhaseTransitionTemperature',
            'MeltingTemperature',
            'SpecificHeatCapacity_Cp',
            'SpecificHeatCapacity_Cv',
            'ThermalConductivity',
            'ThermalDiffusivity',
            'BrittleTemperature'
          ]),
          Crystallinity: {
            DegreeOfCrystallization: thermal(
              'Crystallinity DegreeOfCrystallization',
              { unit: null }
            ),
            ...scalars(thermal, 'Crystallinity ', [
              'GrowthRateOfCrystal',
              'GrowthRateParameterOfAvramiEquation',
              'NucleationParameterOfAvramiEquation',
              'HalflifeOfCrystallization'
            ])
          }
        },
        Mechanical: {
          Tensile: {
            TensileModulus: [
              mech('Tensile TensileModulus 1'),
              mech('Tensile TensileModulus 2')
            ],
            ...scalars(mech, 'Tensile ', [
              'TensileStressAtBreak',
              'TensileStressAtYield',
              'TensileStrength',
              'StressRelaxation',
              'ElongationAtYield',
              'ElongationAtBreak',
              'TensileToughness',
              'FiberTensileModulus',
              'FiberTensileStrength',
              'FiberTensileElongation'
            ]),
            StrainAtBreak: mech('Tensile StrainAtBreak', { unit: null }),
            Conditions: scalars(mech, 'Tensile Conditions ', [
              'StrainRate',
              'PreLoad'
            ])
          },
          Flexural: scalars(mech, 'Flexural ', [
            'FlexuralModulus',
            'FlexuralStressAtBreak',
            'FlexuralStressAtYield',
            'FlexuralToughness'
          ]),
          Compression: scalars(mech, 'Compression ', [
            'CompressionModulus',
            'CompressionStressAtBreak',
            'CompressionStressAtYield',
            'CompressionToughness'
          ]),
          Shear: scalars(mech, 'Shear ', [
            'ShearModulus',
            'ShearStressAtBreak',
            'ShearStressAtYield'
          ]),
          FractureToughness: {
            EssentialWorkOfFracture: fracture('EssentialWorkOfFracture'),
            LinearElastic: fracture('LinearElastic'),
            PlasticElastic: fracture('PlasticElastic')
          },
          Impact: scalars(mech, 'Impact ', [
            'IZOD_Area',
            'IZOD_ImpactEnergy',
            'CharpyImpactEnergy',
            'ImpactToughness'
          ]),
          Hardness: { HardnessValue: mech('Hardness HardnessValue') }
        }
      }
    }
  };
  return { xml, sites };
}

const GROUPS = [
  'matrix',
  'processing',
  'extrusion',
  'filler composition',
  'filler component',
  'thermal',
  'mechanical'
];

function walk(node, visit) {
  if (!node || typeof node !== 'object') return;
  if (Array.isArray(node)) return node.forEach((n) => walk(n, visit));
  visit(node);
  Object.values(node).forEach((v) => walk(v, visit));
}

const literal = (x) => (x && typeof x === 'object' ? x['@value'] : x);
const holds = (key, match) => (n) =>
  [].concat(n[key] ?? []).some((x) => match(literal(x)));

// The node that holds site's value, or for a unit-only site its unit text.
function siteNode(nanopub, site) {
  const pred =
    site.value != null
      ? holds('sio:SIO_000300', (v) => Number(v) === site.value)
      : holds('mm:hasUnitText', (t) => t === site.unit);
  const found = [];
  walk(nanopub, (n) => {
    if (pred(n)) found.push(n);
  });
  return found.length === 1 ? found[0] : `${found.length} nodes`;
}

const commentsOf = (node) =>
  typeof node === 'string' ? node : [].concat(node['rdfs:comment'] ?? []);

// The rdfs:comment list of each site's node, keyed by site name.
function siteComments(nanopub, sites) {
  return Object.fromEntries(
    sites.map((s) => [s.name, commentsOf(siteNode(nanopub, s))])
  );
}

// Every rdfs:comment value in the document.
function allComments(nanopub) {
  const out = [];
  walk(nanopub, (n) => out.push(...[].concat(n['rdfs:comment'] ?? [])));
  return out;
}

function withoutComments(node) {
  if (Array.isArray(node)) return node.map(withoutComments);
  if (!node || typeof node !== 'object') return node;
  return Object.fromEntries(
    Object.entries(node)
      .filter(([k]) => k !== 'rdfs:comment')
      .map(([k, v]) => [k, withoutComments(v)])
  );
}

// Transforms everyFieldXml with attach giving each field's extra keys.
async function run(attach) {
  const { xml, sites } = everyFieldXml(attach);
  const { nanopub, issues } = await transformXmlToNanopub(xml, quietLogger);
  return { nanopub, issues, sites };
}

const note = (name) => `note on ${name}`;
const expectEach = (sites, make) =>
  Object.fromEntries(sites.map((s) => [s.name, make(s.name)]));

// Fields whose builder already publishes their description as rdfs:comment.
const DESCRIBED = [
  'matrix Density',
  'processing Curing Temperature',
  'filler component SphericalParticleDiameter 1',
  'filler component SphericalParticleDiameter 2'
];

describe('XML value field comments', function () {
  afterEach(function () {
    sinon.restore();
  });

  GROUPS.forEach((group) => {
    it(`publishes the comment of each ${group} field on the node holding its value or unit`, async function () {
      const { nanopub, sites } = await run((name) => ({ comment: note(name) }));
      const mine = sites.filter((s) => s.group === group);
      expect(mine).to.not.be.empty;
      expect(siteComments(nanopub, mine)).to.deep.equal(
        expectEach(mine, (name) => [note(name)])
      );
    });
  });

  it('publishes each comment once as a plain string and changes nothing else', async function () {
    sinon.useFakeTimers({ now: 0, toFake: ['Date'] });
    const bare = await run(() => ({}));
    const got = await run((name) => ({ comment: note(name) }));
    expect(allComments(got.nanopub).sort()).to.deep.equal(
      got.sites.map((s) => note(s.name)).sort()
    );
    expect({
      nanopub: withoutComments(got.nanopub),
      issues: got.issues
    }).to.deep.equal({ nanopub: bare.nanopub, issues: bare.issues });
  });

  it('publishes several comments on one field in document order', async function () {
    const { nanopub, sites } = await run((name) => ({
      comment: [`first ${name}`, `second ${name}`, `third ${name}`]
    }));
    expect(siteComments(nanopub, sites)).to.deep.equal(
      expectEach(sites, (name) => [
        `first ${name}`,
        `second ${name}`,
        `third ${name}`
      ])
    );
  });

  it('trims comments, reads the text of an attributed comment and drops blank ones', async function () {
    const { nanopub, sites } = await run((name) => ({
      comment: [
        '',
        `  padded ${name} `,
        '   ',
        { _: `attributed ${name}`, $: { lang: 'en' } },
        { $: { lang: 'en' } }
      ]
    }));
    expect(siteComments(nanopub, sites)).to.deep.equal(
      expectEach(sites, (name) => [`padded ${name}`, `attributed ${name}`])
    );
    expect(JSON.stringify(nanopub)).to.not.include(OBJECT_TEXT);
  });

  ['Comment', 'COMMENT'].forEach((key) => {
    it(`reads a comment element spelled ${key}`, async function () {
      const { nanopub, sites } = await run((name) => ({ [key]: note(name) }));
      expect(siteComments(nanopub, sites)).to.deep.equal(
        expectEach(sites, (name) => [note(name)])
      );
    });
  });

  it('keeps the published description next to the comments of a field', async function () {
    const { nanopub, sites } = await run((name) =>
      DESCRIBED.includes(name)
        ? {
            description: `described ${name}`,
            comment: [`first ${name}`, `second ${name}`]
          }
        : {}
    );
    const described = sites.filter((s) => DESCRIBED.includes(s.name));
    const lists = siteComments(nanopub, described);
    const split = Object.fromEntries(
      Object.entries(lists).map(([name, list]) => [
        name,
        {
          description: list.filter((c) => c === `described ${name}`),
          comments: list.filter((c) => c !== `described ${name}`)
        }
      ])
    );
    expect(split).to.deep.equal(
      expectEach(described, (name) => ({
        description: [`described ${name}`],
        comments: [`first ${name}`, `second ${name}`]
      }))
    );
  });
});
