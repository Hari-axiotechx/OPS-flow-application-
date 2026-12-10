const INDIA_TIME_ZONE = 'Asia/Kolkata';

function validDate(value) {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function parts(date, timeZone) {
  return Object.fromEntries(
    new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(date).map(({ type, value }) => [type, value])
  );
}

export function formatIndiaDateTime(value, options = {}) {
  const date = validDate(value);
  if (!date) return '—';
  return new Intl.DateTimeFormat('en-IN', {
    timeZone: INDIA_TIME_ZONE,
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: true,
    ...options,
  }).format(date);
}

export function formatIndiaDate(value, options = {}) {
  if (!value) return '—';
  // A plain "YYYY-MM-DD" is an Indian calendar date: read it at India midnight (+05:30).
  const date = /^\d{4}-\d{2}-\d{2}$/.test(String(value))
    ? new Date(`${value}T00:00:00+05:30`)
    : validDate(value);
  if (!date || Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('en-IN', {
    timeZone: INDIA_TIME_ZONE,
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    ...options,
  }).format(date);
}

export function indiaDateInputValue(value = new Date()) {
  const date = validDate(value);
  if (!date) return '';
  const dateParts = parts(date, INDIA_TIME_ZONE);
  return `${dateParts.year}-${dateParts.month}-${dateParts.day}`;
}

export function indiaHour(value = new Date()) {
  const date = validDate(value);
  if (!date) return 0;
  return Number(new Intl.DateTimeFormat('en-GB', {
    timeZone: INDIA_TIME_ZONE,
    hour: '2-digit',
    hourCycle: 'h23',
  }).format(date));
}

export function indiaDateTimeInputValue(value = new Date(), roundMinutes = 0) {
  const date = validDate(value);
  if (!date) return '';
  const dateParts = parts(date, INDIA_TIME_ZONE);
  const wallTime = new Date(Date.UTC(
    Number(dateParts.year),
    Number(dateParts.month) - 1,
    Number(dateParts.day),
    Number(dateParts.hour),
    Number(dateParts.minute)
  ));
  if (roundMinutes > 0) {
    wallTime.setUTCMinutes(wallTime.getUTCMinutes() + 1);
    wallTime.setUTCSeconds(0, 0);
    wallTime.setUTCMinutes(
      wallTime.getUTCMinutes() + ((roundMinutes - (wallTime.getUTCMinutes() % roundMinutes)) % roundMinutes)
    );
  }
  const pad = (part) => String(part).padStart(2, '0');
  return `${wallTime.getUTCFullYear()}-${pad(wallTime.getUTCMonth() + 1)}-${pad(wallTime.getUTCDate())}` +
    `T${pad(wallTime.getUTCHours())}:${pad(wallTime.getUTCMinutes())}`;
}

export function parseIndiaDateTimeInput(value) {
  if (!value) return null;
  const [datePart, timePart = '00:00'] = value.split('T');
  const [year, month, day] = datePart.split('-').map(Number);
  const [hour, minute] = timePart.split(':').map(Number);
  const parsed = new Date(Date.UTC(year, month - 1, day, hour, minute));
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}
