/**
 * Pure helper tests — no DOM needed, and the jsdom environment cannot boot in
 * the client image (canvas native binding is unbuilt there).
 *
 * @jest-environment node
 */
import {
  shiftSourcesFor,
  defaultShiftSource,
  shiftSourceForDomain,
  buildShiftTransformFields,
  blankTabNote,
} from '@/composables/useDynamfitShiftSource';

describe('shiftSourcesFor', () => {
  it('offers Booij–Thoone and a shift-factor file for a temperature sweep', () => {
    expect(shiftSourcesFor('temperature')).toEqual(['BT', 'manual']);
  });

  it('offers only a shift-factor file for a master curve', () => {
    expect(shiftSourcesFor('frequency')).toEqual(['manual']);
  });
});

describe('defaultShiftSource', () => {
  it('selects Booij–Thoone when ω-T is ticked on a temperature sweep', () => {
    expect(defaultShiftSource('temperature')).toBe('BT');
  });

  it('selects the shift-factor file when ω-T is ticked on a master curve', () => {
    expect(defaultShiftSource('frequency')).toBe('manual');
  });
});

describe('shiftSourceForDomain', () => {
  it('turns Booij–Thoone into the shift-factor file on a switch to a master curve', () => {
    expect(shiftSourceForDomain('BT', 'frequency')).toBe('manual');
  });

  it('keeps the shift-factor file in either domain', () => {
    expect(shiftSourceForDomain('manual', 'frequency')).toBe('manual');
    expect(shiftSourceForDomain('manual', 'temperature')).toBe('manual');
  });

  it('keeps Booij–Thoone on a temperature sweep', () => {
    expect(shiftSourceForDomain('BT', 'temperature')).toBe('BT');
  });
});

describe('buildShiftTransformFields — Booij–Thoone', () => {
  const bt = {
    domain: 'temperature' as const,
    source: 'BT' as const,
    reference: '',
    referenceEstimated: false,
    shiftFile: '',
    sweepFrequency: 10,
  };

  it('sends a typed reference temperature as a number in Tg', () => {
    expect(buildShiftTransformFields({ ...bt, reference: '120' })).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      Tg: 120,
    });
    expect(buildShiftTransformFields({ ...bt, reference: '-15.5' })).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      Tg: -15.5,
    });
  });

  it('sends a typed 0 °C reference as Tg: 0', () => {
    expect(buildShiftTransformFields({ ...bt, reference: '0' })).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      Tg: 0,
    });
  });

  // Sent as typed, so the server can refuse it instead of seeing a blank box.
  const notNumbers = [
    '12o',
    '120 °C',
    '12,5',
    '\u221215', // a typographic minus
    'nan',
    'Infinity',
  ];

  it('sends a typed reference that is not a number in Tg as the text typed', () => {
    for (const reference of notNumbers) {
      expect(buildShiftTransformFields({ ...bt, reference })).toEqual({
        transform_method: 'BT',
        sweep_frequency: 10,
        Tg: reference,
      });
    }
  });

  it('sends text that is not a number without its surrounding spaces', () => {
    expect(
      buildShiftTransformFields({ ...bt, reference: '  120 °C ' })
    ).toEqual({ transform_method: 'BT', sweep_frequency: 10, Tg: '120 °C' });
  });

  it('sends text that is not a number along with an uploaded shift file', () => {
    const shiftFile = 'sweep_shiftfactors.tsv';
    expect(
      buildShiftTransformFields({ ...bt, shiftFile, reference: '12o' })
    ).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      Tg: '12o',
      shift_reference_file: shiftFile,
    });
  });

  it('sends no text typed for a reference the fit does not use', () => {
    const shiftFile = 'sweep_shiftfactors.tsv';
    for (const reference of notNumbers) {
      expect(
        buildShiftTransformFields({ ...bt, reference, referenceEstimated: true })
      ).toEqual({
        transform_method: 'BT',
        sweep_frequency: 10,
        Tg_estimate: true,
      });
      expect(
        buildShiftTransformFields({
          ...bt,
          source: 'manual',
          reference,
          shiftFile,
        })
      ).toEqual({
        transform_method: 'manual',
        sweep_frequency: 10,
        shift_file_name: shiftFile,
      });
    }
  });

  it('sends neither Tg nor Tg_estimate for a blank field with the box unticked', () => {
    // The server then refers the shift factors to the tan δ peak.
    for (const reference of ['', '   ', null, undefined]) {
      expect(buildShiftTransformFields({ ...bt, reference })).toEqual({
        transform_method: 'BT',
        sweep_frequency: 10,
      });
    }
  });

  it('sends Tg_estimate and no Tg when Use Estimated is ticked, whatever is typed', () => {
    for (const reference of ['', '120', '0', null]) {
      expect(
        buildShiftTransformFields({ ...bt, reference, referenceEstimated: true })
      ).toEqual({
        transform_method: 'BT',
        sweep_frequency: 10,
        Tg_estimate: true,
      });
    }
  });

  it('sends an uploaded shift file as shift_reference_file, never shift_file_name', () => {
    const shiftFile = 'sweep_shiftfactors.tsv';
    expect(buildShiftTransformFields({ ...bt, shiftFile, reference: '120' })).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      Tg: 120,
      shift_reference_file: shiftFile,
    });
    expect(buildShiftTransformFields({ ...bt, shiftFile })).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      shift_reference_file: shiftFile,
    });
    expect(
      buildShiftTransformFields({ ...bt, shiftFile, referenceEstimated: true })
    ).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      Tg_estimate: true,
      shift_reference_file: shiftFile,
    });
  });
});

describe('buildShiftTransformFields — shift-factor file', () => {
  const shiftFile = 'curve_shiftfactors.tsv';

  it('sends only the method, the frequency and the file name in either domain', () => {
    for (const domain of ['temperature', 'frequency'] as const) {
      expect(
        buildShiftTransformFields({
          domain,
          source: 'manual',
          reference: '',
          referenceEstimated: false,
          shiftFile,
          sweepFrequency: 10,
        })
      ).toEqual({
        transform_method: 'manual',
        sweep_frequency: 10,
        shift_file_name: shiftFile,
      });
    }
  });

  it('leaves a reference kept from Booij–Thoone off the request', () => {
    for (const domain of ['temperature', 'frequency'] as const) {
      for (const referenceEstimated of [false, true]) {
        expect(
          buildShiftTransformFields({
            domain,
            source: 'manual',
            reference: '120',
            referenceEstimated,
            shiftFile,
            sweepFrequency: 10,
          })
        ).toEqual({
          transform_method: 'manual',
          sweep_frequency: 10,
          shift_file_name: shiftFile,
        });
      }
    }
  });

  it('uses the kept reference again once Booij–Thoone is chosen back', () => {
    const inputs = {
      domain: 'temperature' as const,
      reference: '120',
      referenceEstimated: false,
      shiftFile,
      sweepFrequency: 10,
    };
    expect(buildShiftTransformFields({ ...inputs, source: 'manual' })).toEqual({
      transform_method: 'manual',
      sweep_frequency: 10,
      shift_file_name: shiftFile,
    });
    expect(buildShiftTransformFields({ ...inputs, source: 'BT' })).toEqual({
      transform_method: 'BT',
      sweep_frequency: 10,
      Tg: 120,
      shift_reference_file: shiftFile,
    });
  });

  it('sends no transform until a shift file is uploaded', () => {
    for (const domain of ['temperature', 'frequency'] as const) {
      for (const noFile of ['', null, undefined]) {
        expect(
          buildShiftTransformFields({
            domain,
            source: 'manual',
            reference: '120',
            referenceEstimated: false,
            shiftFile: noFile,
            sweepFrequency: 10,
          })
        ).toEqual({ transform_method: 'none' });
      }
    }
  });
});

describe('buildShiftTransformFields — measurement frequency', () => {
  const inputs = {
    reference: '',
    referenceEstimated: false,
    shiftFile: 'curve_shiftfactors.tsv',
  };
  const requests = [
    { ...inputs, domain: 'temperature', source: 'BT' },
    { ...inputs, domain: 'temperature', source: 'manual' },
    { ...inputs, domain: 'frequency', source: 'manual' },
  ] as const;

  it('sends the 1 Hz default, 6.2832 rad/s, for an emptied box', () => {
    for (const request of requests) {
      expect(
        buildShiftTransformFields({ ...request, sweepFrequency: '' })
          .sweep_frequency
      ).toBe(6.2832);
    }
  });

  it('sends a typed 0 as typed, for the server to refuse', () => {
    for (const request of requests) {
      expect(
        buildShiftTransformFields({ ...request, sweepFrequency: 0 })
          .sweep_frequency
      ).toBe(0);
    }
  });
});

describe('blankTabNote', () => {
  // The tab that shows the other domain's response: frequency for a
  // temperature sweep, temperature for a master curve.
  const crossTab = (domain: 'temperature' | 'frequency') =>
    domain === 'temperature'
      ? ('frequency' as const)
      : ('temperature' as const);
  const domains = ['temperature', 'frequency'] as const;
  const methods = ['none', 'BT', 'manual'] as const;
  const files = ['', 'curve_shiftfactors.tsv'];
  const tabsFor = (domain: 'temperature' | 'frequency') =>
    [crossTab(domain), 'shift'] as const;
  const note = (
    domain: 'temperature' | 'frequency',
    tab: 'temperature' | 'frequency' | 'shift',
    transformMethod: 'none' | 'BT' | 'manual',
    shiftFile: string
  ) =>
    blankTabNote({ domain, tab, transformMethod, shiftFile, built: false });

  it('asks a temperature sweep to tick ω-T while it is unticked', () => {
    for (const tab of tabsFor('temperature')) {
      for (const shiftFile of files) {
        expect(note('temperature', tab, 'none', shiftFile)).toContain(
          'ω-T Transformation'
        );
      }
    }
  });

  it('asks a master curve to tick ω-T and upload a shift-factor file', () => {
    for (const tab of tabsFor('frequency')) {
      const text = note('frequency', tab, 'none', '');
      expect(text).toContain('ω-T Transformation');
      expect(text).toContain('shift-factor file');
      expect(text).not.toContain('Booij–Thoone');
    }
  });

  it('asks a master curve to tick ω-T even with a file loaded', () => {
    for (const tab of tabsFor('frequency')) {
      const text = note('frequency', tab, 'none', 'curve_shiftfactors.tsv');
      expect(text).toContain('ω-T Transformation');
      expect(text).not.toContain('Booij–Thoone');
    }
  });

  it('asks a temperature sweep for a file or Booij–Thoone', () => {
    for (const tab of tabsFor('temperature')) {
      const text = note('temperature', tab, 'manual', '');
      expect(text).toContain('shift-factor file');
      expect(text).toContain('Booij–Thoone');
      expect(text).not.toContain('ω-T Transformation');
    }
  });

  it('asks a master curve for a file and never Booij–Thoone', () => {
    for (const tab of tabsFor('frequency')) {
      const text = note('frequency', tab, 'manual', '');
      expect(text).toContain('shift-factor file');
      expect(text).not.toContain('Booij–Thoone');
      expect(text).not.toContain('ω-T Transformation');
    }
  });

  it('asks for Update once ω-T is ticked with a source that can run', () => {
    const ready = [
      ['temperature', 'BT', ''],
      ['temperature', 'BT', 'sweep_shiftfactors.tsv'],
      ['temperature', 'manual', 'sweep_shiftfactors.tsv'],
      ['frequency', 'manual', 'curve_shiftfactors.tsv'],
    ] as const;
    for (const [domain, method, shiftFile] of ready) {
      for (const tab of tabsFor(domain)) {
        const text = note(domain, tab, method, shiftFile);
        expect(text).toContain('Update');
        expect(text).not.toContain('ω-T Transformation');
      }
    }
  });

  it('never offers Booij–Thoone for a master curve', () => {
    for (const tab of tabsFor('frequency')) {
      for (const method of methods) {
        for (const shiftFile of files) {
          const text = note('frequency', tab, method, shiftFile);
          expect(text).toBeTruthy();
          expect(text).not.toContain('Booij–Thoone');
        }
      }
    }
  });

  it('names the response or shift factors each blank tab would show', () => {
    const shows = {
      temperature: 'frequency response',
      frequency: 'temperature response',
    };
    for (const domain of domains) {
      for (const method of methods) {
        for (const shiftFile of files) {
          expect(note(domain, crossTab(domain), method, shiftFile)).toContain(
            shows[domain]
          );
          expect(note(domain, 'shift', method, shiftFile)).toContain(
            'shift factors applied'
          );
        }
      }
    }
  });

  it('gives no note for a tab whose charts are built', () => {
    for (const domain of domains) {
      for (const tab of tabsFor(domain)) {
        for (const transformMethod of methods) {
          for (const shiftFile of files) {
            expect(
              blankTabNote({
                domain,
                tab,
                transformMethod,
                shiftFile,
                built: true,
              })
            ).toBeFalsy();
          }
        }
      }
    }
  });
});

describe('blankTabNote — every tab, every state', () => {
  const allTabs = [
    'frequency',
    'temperature',
    'relaxation',
    'spectrum',
    'shift',
    'upload',
    'prony',
  ] as const;
  const fitTabs = ['relaxation', 'spectrum', 'prony'] as const;
  const domains = ['temperature', 'frequency'] as const;
  const methods = ['none', 'BT', 'manual'] as const;
  const files = ['', 'sweep_shiftfactors.tsv'];

  it('asks for a data source on every tab before any data is loaded', () => {
    for (const tab of allTabs) {
      for (const transformMethod of methods) {
        for (const shiftFile of files) {
          expect(
            blankTabNote({
              domain: null,
              tab,
              transformMethod,
              shiftFile,
              built: false,
            })
          ).toBe('Choose a data source in the settings panel to begin.');
        }
      }
    }
  });

  it('tells a temperature sweep what its relaxation tabs need', () => {
    const purposes = {
      relaxation: 'compute the relaxation modulus from this temperature data',
      spectrum: 'compute the discrete spectrum from this temperature data',
      prony: 'compute the Prony coefficients from this temperature data',
    };
    const frequencyPurpose =
      'compute the frequency response from this temperature data';
    for (const tab of fitTabs) {
      for (const transformMethod of methods) {
        for (const shiftFile of files) {
          const inputs = {
            domain: 'temperature' as const,
            transformMethod,
            shiftFile,
            built: false,
          };
          const frequencyNote = blankTabNote({ ...inputs, tab: 'frequency' });
          expect(frequencyNote).toContain(frequencyPurpose);
          expect(blankTabNote({ ...inputs, tab })).toBe(
            (frequencyNote as string).replace(frequencyPurpose, purposes[tab])
          );
        }
      }
    }
  });

  it('gives no relaxation-tab note on a master curve or once built', () => {
    for (const domain of domains) {
      for (const tab of fitTabs) {
        for (const transformMethod of methods) {
          for (const shiftFile of files) {
            const built = domain === 'temperature';
            expect(
              blankTabNote({ domain, tab, transformMethod, shiftFile, built })
            ).toBeNull();
          }
        }
      }
    }
  });

  it('gives no note for Uploaded Data once data is loaded', () => {
    for (const domain of domains) {
      for (const transformMethod of methods) {
        for (const shiftFile of files) {
          for (const built of [false, true]) {
            expect(
              blankTabNote({
                domain,
                tab: 'upload',
                transformMethod,
                shiftFile,
                built,
              })
            ).toBeNull();
          }
        }
      }
    }
  });
});
