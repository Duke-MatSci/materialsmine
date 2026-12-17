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
  };

  it('sends a typed reference temperature as a number in Tg', () => {
    expect(buildShiftTransformFields({ ...bt, reference: '120' })).toEqual({
      transform_method: 'BT',
      Tg: 120,
    });
    expect(buildShiftTransformFields({ ...bt, reference: '-15.5' })).toEqual({
      transform_method: 'BT',
      Tg: -15.5,
    });
  });

  it('sends a typed 0 °C reference as Tg: 0', () => {
    expect(buildShiftTransformFields({ ...bt, reference: '0' })).toEqual({
      transform_method: 'BT',
      Tg: 0,
    });
  });

  it('sends neither Tg nor Tg_estimate for a blank field with the box unticked', () => {
    // The server then refers the shift factors to the tan δ peak.
    for (const reference of ['', '   ', null, undefined]) {
      expect(buildShiftTransformFields({ ...bt, reference })).toEqual({
        transform_method: 'BT',
      });
    }
  });

  it('sends Tg_estimate and no Tg when Use Estimated is ticked, whatever is typed', () => {
    for (const reference of ['', '120', '0', null]) {
      expect(
        buildShiftTransformFields({ ...bt, reference, referenceEstimated: true })
      ).toEqual({ transform_method: 'BT', Tg_estimate: true });
    }
  });

  it('sends an uploaded shift file as shift_reference_file, never shift_file_name', () => {
    const shiftFile = 'sweep_shiftfactors.tsv';
    expect(buildShiftTransformFields({ ...bt, shiftFile, reference: '120' })).toEqual({
      transform_method: 'BT',
      Tg: 120,
      shift_reference_file: shiftFile,
    });
    expect(buildShiftTransformFields({ ...bt, shiftFile })).toEqual({
      transform_method: 'BT',
      shift_reference_file: shiftFile,
    });
    expect(
      buildShiftTransformFields({ ...bt, shiftFile, referenceEstimated: true })
    ).toEqual({
      transform_method: 'BT',
      Tg_estimate: true,
      shift_reference_file: shiftFile,
    });
  });
});

describe('buildShiftTransformFields — shift-factor file', () => {
  const shiftFile = 'curve_shiftfactors.tsv';

  it('sends only the method and the file name in either domain', () => {
    for (const domain of ['temperature', 'frequency'] as const) {
      expect(
        buildShiftTransformFields({
          domain,
          source: 'manual',
          reference: '',
          referenceEstimated: false,
          shiftFile,
        })
      ).toEqual({ transform_method: 'manual', shift_file_name: shiftFile });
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
          })
        ).toEqual({ transform_method: 'manual', shift_file_name: shiftFile });
      }
    }
  });

  it('uses the kept reference again once Booij–Thoone is chosen back', () => {
    const inputs = {
      domain: 'temperature' as const,
      reference: '120',
      referenceEstimated: false,
      shiftFile,
    };
    expect(buildShiftTransformFields({ ...inputs, source: 'manual' })).toEqual({
      transform_method: 'manual',
      shift_file_name: shiftFile,
    });
    expect(buildShiftTransformFields({ ...inputs, source: 'BT' })).toEqual({
      transform_method: 'BT',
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
          })
        ).toEqual({ transform_method: 'none' });
      }
    }
  });
});
