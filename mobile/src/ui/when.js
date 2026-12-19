/** Dates the way a conversation list shows them. */

const DAY_MS = 24 * 60 * 60 * 1000;

function daysAgo(date, now) {
  const start = (value) => new Date(value.getFullYear(), value.getMonth(), value.getDate()).getTime();
  // Rounded: a day with a clock change is 23 or 25 hours long.
  return Math.round((start(now) - start(date)) / DAY_MS);
}

/** 'today' | 'yesterday' | 'week' | 'older': the heading a row falls under. */
export function dayGroup(timestamp, now = new Date()) {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return 'older';
  const days = daysAgo(date, now);
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  return days < 7 ? 'week' : 'older';
}

/** The hour for today, the weekday within a week, the date before that. */
export function shortWhen(timestamp, language, now = new Date()) {
  const date = new Date(timestamp);
  if (!timestamp || Number.isNaN(date.getTime())) return '';
  const days = daysAgo(date, now);
  if (days <= 0) return date.toLocaleTimeString(language, { hour: '2-digit', minute: '2-digit' });
  if (days < 7) return date.toLocaleDateString(language, { weekday: 'short' });
  return date.toLocaleDateString(language, {
    day: 'numeric', month: 'short', ...(date.getFullYear() === now.getFullYear() ? {} : { year: 'numeric' }),
  });
}

/** 'morning' | 'afternoon' | 'evening' */
export function dayPart(now = new Date()) {
  const hour = now.getHours();
  if (hour >= 5 && hour < 12) return 'morning';
  return hour >= 12 && hour < 18 ? 'afternoon' : 'evening';
}
