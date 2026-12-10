// Only these two environments exist in the app.
export const ENVIRONMENTS = ['QA', 'PROD'];
export const DEFAULT_ENVIRONMENT = 'PROD';

// Old records may carry DEV / UAT. Fall back to PROD so the dropdown always has a valid value.
export function normalizeEnvironment(value) {
  const v = String(value || '').trim().toUpperCase();
  return ENVIRONMENTS.includes(v) ? v : DEFAULT_ENVIRONMENT;
}
