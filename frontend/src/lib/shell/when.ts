import { clock, type Clock } from '$lib/shell/clock.svelte';
import { counted } from '$lib/entity/entity-counts';

const JUST_NOW_SECONDS = 90;

const MINUTE = 60;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

export function sayWhen(at: number, now: number): string {
	const away = at - now;
	const seconds = Math.abs(away);
	if (seconds < JUST_NOW_SECONDS) return away < 0 ? 'just now' : 'any moment';
	if (seconds < HOUR) {
		const minutes = Math.round(seconds / MINUTE);
		return away < 0 ? `${minutes} minutes ago` : `in ${minutes} minutes`;
	}
	if (seconds < DAY) {
		const hours = Math.round(seconds / HOUR);
		if (hours === 1) return away < 0 ? 'an hour ago' : 'in an hour';
		return away < 0 ? `${hours} hours ago` : `in ${hours} hours`;
	}
	const days = Math.max(1, away < 0 ? daysBack(at, now) : daysBack(now, at));
	if (days === 1) return away < 0 ? 'yesterday' : 'tomorrow';
	return away < 0 ? `${days} days ago` : `in ${days} days`;
}

export const NOT_ENOUGH_TO_SAY = 'Not enough to say yet';

export const SLOWER_IN_ECO = 'slower in eco mode';

const STEPS: readonly { upTo: number; step: number; unit: number; name: string }[] = [
	{ upTo: HOUR, step: 5 * MINUTE, unit: MINUTE, name: 'minute' },
	{ upTo: 6 * HOUR, step: HOUR, unit: HOUR, name: 'hour' },
	{ upTo: 2 * DAY, step: 3 * HOUR, unit: HOUR, name: 'hour' },
	{ upTo: Number.POSITIVE_INFINITY, step: DAY, unit: DAY, name: 'day' }
];

const LOW_UNITS: readonly { below: number; size: number; name: string }[] = [
	{ below: HOUR, size: 5 * MINUTE, name: 'minute' },
	{ below: 2 * DAY, size: HOUR, name: 'hour' },
	{ below: Number.POSITIVE_INFINITY, size: DAY, name: 'day' }
];

function many(n: number, name: string): string {
	return name === 'minute' && n === 60 ? 'an hour' : `${counted(n)} ${name}${n === 1 ? '' : 's'}`;
}

function outOfOrder(low: number, high: number): boolean {
	return !Number.isFinite(low) || !Number.isFinite(high) || low < 0 || high < low;
}

export function sayWindow(
	low: number | null | undefined,
	high: number | null | undefined,
	eco = false
): string {
	if (low === null || low === undefined || high === null || high === undefined) {
		return NOT_ENOUGH_TO_SAY;
	}
	if (outOfOrder(low, high)) {
		return NOT_ENOUGH_TO_SAY;
	}
	if (high < MINUTE) return 'under a minute';
	if (high <= 5 * MINUTE) return 'under 5 minutes';
	const said = inSteps(low, high);
	return eco ? `${said}, ${SLOWER_IN_ECO}` : said;
}

function inSteps(low: number, high: number): string {
	const band = STEPS.find((one) => high <= one.upTo) ?? STEPS[STEPS.length - 1];
	const count = (seconds: number) => Math.round(seconds / band.unit);
	const top = count(Math.ceil(high / band.step) * band.step);
	const bottom = count(Math.floor(low / band.step) * band.step);
	const to = many(top, band.name);
	if (bottom === 0) {
		if (low < STEPS[0].step) return `under ${to}`;
		const own = LOW_UNITS.find((one) => low < one.below) ?? LOW_UNITS[LOW_UNITS.length - 1];
		const n = Math.floor(low / own.size) * (own.name === 'minute' ? 5 : 1);
		return own.name === band.name
			? `about ${counted(n)} to ${to}`
			: `about ${many(n, own.name)} to ${to}`;
	}
	if (bottom === top) return `about ${to}`;
	if (band.name === 'minute' && top === 60) return `about ${counted(bottom)} to 60 minutes`;
	return `about ${counted(bottom)} to ${to}`;
}

export function sayAgo(at: number, now: number): string {
	return at >= now ? 'just now' : sayWhen(at, now);
}

function shapesFor(hours: Clock, timeZone: string | undefined) {
	const hourCycle = hours === '24' ? 'h23' : 'h12';
	return {
		moment: new Intl.DateTimeFormat(undefined, {
			dateStyle: 'medium',
			timeStyle: 'medium',
			hourCycle,
			timeZone
		}),
		time: new Intl.DateTimeFormat(undefined, { timeStyle: 'medium', hourCycle, timeZone }),
		clockTime: new Intl.DateTimeFormat(undefined, {
			timeStyle: 'short',
			hourCycle,
			timeZone: 'UTC'
		}),
		logTime: new Intl.DateTimeFormat(undefined, {
			hour: 'numeric',
			minute: '2-digit',
			second: '2-digit',
			fractionalSecondDigits: 3,
			hourCycle,
			timeZone
		}),
		day: new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone }),
		parts: new Intl.DateTimeFormat('en-US', {
			year: 'numeric',
			month: 'numeric',
			day: 'numeric',
			hour: 'numeric',
			minute: 'numeric',
			second: 'numeric',
			hourCycle: 'h23',
			timeZone
		})
	};
}

const SHAPES = new Map<string, ReturnType<typeof shapesFor>>();

function shapes(): ReturnType<typeof shapesFor> {
	const key = `${clock.hours} ${clock.zone ?? ''}`;
	let made = SHAPES.get(key);
	if (made === undefined) {
		made = shapesFor(clock.hours, readable(clock.zone));
		SHAPES.set(key, made);
	}
	return made;
}

function readable(zone: string | undefined): string | undefined {
	if (zone === undefined) return undefined;
	try {
		new Intl.DateTimeFormat(undefined, { timeZone: zone });
		return zone;
	} catch {
		return undefined;
	}
}

const CALENDAR_DAY = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone: 'UTC' });

function wallClock(at: number): {
	year: number;
	month: number;
	day: number;
	hour: number;
	minute: number;
	second: number;
} {
	const found: Record<string, number> = {};
	for (const part of shapes().parts.formatToParts(at * 1000)) {
		if (part.type !== 'literal') found[part.type] = Number(part.value);
	}
	return {
		year: found.year,
		month: found.month,
		day: found.day,
		hour: found.hour,
		minute: found.minute,
		second: found.second
	};
}

function rightNow(): number {
	return Date.now() / 1000;
}

export function exactly(at: number): string {
	return shapes().moment.format(at * 1000);
}

export function timeOfDay(at: number): string {
	return shapes().time.format(at * 1000);
}

export function logTime(at: number): string {
	return shapes().logTime.format(at * 1000);
}

export function clockTime(value: string): string {
	const parts = value.match(/^(\d{1,2}):(\d{2})$/);
	if (!parts) return value;
	return shapes().clockTime.format(Date.UTC(2000, 0, 1, Number(parts[1]), Number(parts[2])));
}

export function clockHour(value: string): string {
	const said = clockTime(value);
	return clock.hours === '12' ? said.replace(/:00(?!\d)/, '') : said;
}

export function dayOf(at: number): string {
	return shapes().day.format(at * 1000);
}

// quirk: JavaScript reads a bare date such as 1991-07-09 as midnight UTC, a day early west of Greenwich
export function calendarDay(value: string): string {
	const parts = value.match(/^(\d{4})-(\d{2})-(\d{2})$/);
	if (parts) {
		return CALENDAR_DAY.format(Date.UTC(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3])));
	}
	const parsed = Date.parse(value);
	return Number.isNaN(parsed) ? value : dayOf(parsed / 1000);
}

function daysBack(at: number, now: number): number {
	const dayCount = (seconds: number) => {
		const wall = wallClock(seconds);
		return Date.UTC(wall.year, wall.month - 1, wall.day) / (DAY * 1000);
	};
	return dayCount(now) - dayCount(at);
}

export function dayHeading(at: number, now: number = rightNow()): string {
	const back = daysBack(at, now);
	if (back === 0) return 'Today';
	if (back === 1) return 'Yesterday';
	return dayOf(at);
}

export function dayStarts(
	moments: readonly (number | null)[],
	now: number = rightNow()
): (string | null)[] {
	let current: string | null = null;
	return moments.map((at) => {
		if (at === null) return null;
		const day = dayHeading(at, now);
		if (day === current) return null;
		current = day;
		return day;
	});
}

export function onRecord(
	at: number,
	{ now = rightNow(), inline = false }: { now?: number; inline?: boolean } = {}
): string {
	const back = daysBack(at, now);
	if (back !== 0 && back !== 1) return exactly(at);
	const day = back === 0 ? 'Today' : 'Yesterday';
	return `${inline ? day.toLowerCase() : day} ${timeOfDay(at)}`;
}

export function span(since: number, at: number, now: number = rightNow()): string {
	if (since >= at) return onRecord(at, { now });
	const end = daysBack(since, at) === 0 ? timeOfDay(at) : onRecord(at, { now });
	return `${onRecord(since, { now })} \u2014 ${end}`;
}

export function stampForAFileName(when: Date): string {
	const two = (part: number) => String(part).padStart(2, '0');
	const wall = wallClock(when.getTime() / 1000);
	return (
		`${wall.year}-${two(wall.month)}-${two(wall.day)}` +
		` ${two(wall.hour)}-${two(wall.minute)}-${two(wall.second)}`
	);
}
