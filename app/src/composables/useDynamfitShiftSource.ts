// Pure helpers for the Tri-VE shift-factor source: which sources each domain
// offers, the transform fields an extract request carries, and the note a
// blank result tab shows. No Vue imports,
// so they run under jest's node environment.

import { SWEEP_FREQUENCY_DEFAULT } from './useDynamfitDefaults';

export type ShiftDomain = 'temperature' | 'frequency';
export type ShiftSource = 'BT' | 'manual';

export interface ShiftSourceInputs {
  domain: ShiftDomain;
  source: ShiftSource;
  reference?: string | number | null;
  referenceEstimated: boolean;
  shiftFile?: string | null;
  // In rad/s; '' is an emptied box and stands for the default.
  sweepFrequency: number | '';
}

export interface ShiftTransformFields {
  transform_method: 'BT' | 'manual' | 'none';
  // Text that is not a number goes as typed, for the server to refuse.
  Tg?: number | string;
  Tg_estimate?: true;
  shift_file_name?: string;
  shift_reference_file?: string;
  sweep_frequency?: number;
}

// Booij–Thoone reads a temperature sweep's own moduli, so a master curve can
// only take its shift factors from a file.
export function shiftSourcesFor (domain: ShiftDomain): ShiftSource[] {
  return domain === 'temperature' ? ['BT', 'manual'] : ['manual'];
}

export function defaultShiftSource (domain: ShiftDomain): ShiftSource {
  return shiftSourcesFor(domain)[0];
}

// Keep the chosen source when the new domain offers it, else its default.
export function shiftSourceForDomain (
  source: ShiftSource,
  domain: ShiftDomain
): ShiftSource {
  return shiftSourcesFor(domain).includes(source)
    ? source
    : defaultShiftSource(domain);
}

function referenceField (
  reference: string | number | null | undefined
): number | string | null {
  if (reference === null || reference === undefined) return null;
  const text = String(reference).trim();
  if (text === '') return null;
  const value = Number(text);
  return Number.isFinite(value) ? value : text;
}

export function buildShiftTransformFields (
  inputs: ShiftSourceInputs
): ShiftTransformFields {
  const source = shiftSourceForDomain(inputs.source, inputs.domain);
  const shiftFile = inputs.shiftFile || '';
  const sweepFrequency =
    inputs.sweepFrequency === '' ? SWEEP_FREQUENCY_DEFAULT : inputs.sweepFrequency;
  if (source === 'manual') {
    if (!shiftFile) return { transform_method: 'none' };
    return {
      transform_method: 'manual',
      sweep_frequency: sweepFrequency,
      shift_file_name: shiftFile,
    };
  }
  const fields: ShiftTransformFields = {
    transform_method: 'BT',
    sweep_frequency: sweepFrequency,
  };
  if (inputs.referenceEstimated) {
    fields.Tg_estimate = true;
  } else {
    const tg = referenceField(inputs.reference);
    if (tg !== null) fields.Tg = tg;
  }
  if (shiftFile) fields.shift_reference_file = shiftFile;
  return fields;
}

export type ResultTab =
  | ShiftDomain
  | 'shift'
  | 'relaxation'
  | 'spectrum'
  | 'prony'
  | 'upload';

const FIT_TAB_PURPOSES: Partial<Record<ResultTab, string>> = {
  relaxation: 'compute the relaxation modulus from this temperature data',
  spectrum: 'compute the discrete spectrum from this temperature data',
  prony: 'compute the Prony coefficients from this temperature data',
};

export interface BlankTabInputs {
  // Null while no data is loaded.
  domain: ShiftDomain | null;
  tab: ResultTab;
  transformMethod: 'none' | ShiftSource;
  shiftFile?: string | null;
  built: boolean;
}

function transformTabPurpose (tab: ResultTab, domain: ShiftDomain): string {
  if (tab === 'shift') return 'see the shift factors applied to this data';
  return domain === 'temperature'
    ? 'compute the frequency response from this temperature data'
    : 'compute the temperature response from this frequency data';
}

// Say what a blank result tab still needs: data, ω-T ticked, a shift factor
// source that can run, or an Update. Null when the tab has nothing missing.
export function blankTabNote (inputs: BlankTabInputs): string | null {
  const { domain, tab, transformMethod, built } = inputs;
  if (domain === null) {
    return 'Choose a data source in the settings panel to begin.';
  }
  if (built || tab === domain || tab === 'upload') return null;
  const fitPurpose = FIT_TAB_PURPOSES[tab];
  // A master curve always builds its fit tabs, so an empty one has nothing
  // the user could supply.
  if (fitPurpose && domain === 'frequency') return null;
  const purpose = fitPurpose ?? transformTabPurpose(tab, domain);
  if (transformMethod === 'none') {
    return domain === 'temperature'
      ? `Check ω-T Transformation in the settings panel to ${purpose}.`
      : 'Check ω-T Transformation and upload a shift-factor file to ' +
          `${purpose}.`;
  }
  const source = shiftSourceForDomain(transformMethod, domain);
  if (source === 'manual' && !inputs.shiftFile) {
    return domain === 'temperature'
      ? `Upload a shift-factor file, or choose Booij–Thoone, to ${purpose}.`
      : `Upload a shift-factor file to ${purpose}.`;
  }
  return `Press Update to ${purpose}.`;
}
