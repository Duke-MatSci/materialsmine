// Pure helpers for the Tri-VE shift-factor source: which sources each domain
// offers and the transform fields an extract request carries. No Vue imports,
// so they run under jest's node environment.

export type ShiftDomain = 'temperature' | 'frequency';
export type ShiftSource = 'BT' | 'manual';

export interface ShiftSourceInputs {
  domain: ShiftDomain;
  source: ShiftSource;
  reference?: string | number | null;
  referenceEstimated: boolean;
  shiftFile?: string | null;
}

export interface ShiftTransformFields {
  transform_method: 'BT' | 'manual' | 'none';
  Tg?: number;
  Tg_estimate?: true;
  shift_file_name?: string;
  shift_reference_file?: string;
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

function referenceNumber (
  reference: string | number | null | undefined
): number | null {
  if (reference === null || reference === undefined) return null;
  const text = String(reference).trim();
  if (text === '') return null;
  const value = Number(text);
  return Number.isFinite(value) ? value : null;
}

export function buildShiftTransformFields (
  inputs: ShiftSourceInputs
): ShiftTransformFields {
  const source = shiftSourceForDomain(inputs.source, inputs.domain);
  const shiftFile = inputs.shiftFile || '';
  if (source === 'manual') {
    if (!shiftFile) return { transform_method: 'none' };
    return { transform_method: 'manual', shift_file_name: shiftFile };
  }
  const fields: ShiftTransformFields = { transform_method: 'BT' };
  if (inputs.referenceEstimated) {
    fields.Tg_estimate = true;
  } else {
    const tg = referenceNumber(inputs.reference);
    if (tg !== null) fields.Tg = tg;
  }
  if (shiftFile) fields.shift_reference_file = shiftFile;
  return fields;
}
