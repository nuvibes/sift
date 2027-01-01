import { sayDuration } from '$lib/shell/duration';
import { size } from '$lib/library/facts';
import { clockTime } from '$lib/shell/when';

import type { components } from '$lib/api/schema';

export type Figure = components['schemas']['Figure'];
export type Unit = Figure['unit'];

const ABOUT_OVER = 100_000;

function nearest(numerator: number, denominator: number): number {
	return Math.floor((2 * numerator + denominator) / (2 * denominator));
}

export function countWords(value: number): string {
	if (value > ABOUT_OVER) return `about ${(nearest(value, 1000) * 1000).toLocaleString('en-US')}`;
	return value.toLocaleString('en-US');
}

function counted(value: number, one: string, more: string): string {
	return value === 1 ? `1 ${one}` : `${countWords(value)} ${more}`;
}

export function lengthWords(ms: number): string {
	if (ms <= 0) return '0 min';
	return sayDuration(ms / 1000) ?? '0 min';
}

export function clockWords(minute: number): string {
	const wrapped = ((minute % 1440) + 1440) % 1440;
	const two = (part: number) => String(part).padStart(2, '0');
	return `${two(Math.floor(wrapped / 60))}:${two(wrapped % 60)}`;
}

export function timeWords(minute: number): string {
	return clockTime(clockWords(minute));
}

export function worthACard(figure: Figure): boolean {
	return figure.unit === 'minute_of_day' || figure.value !== 0;
}

export function drawsAnything(block: components['schemas']['InsightsBlock']): boolean {
	return (
		block.figures.some(worthACard) ||
		Boolean(block.chart) ||
		(block.calendar?.days.length ?? 0) > 0 ||
		block.lists.length > 0 ||
		block.statements.length > 0 ||
		(block.notes?.length ?? 0) > 0
	);
}

const NOUNS: Partial<Record<Unit, readonly [string, string]>> = {
	views: ['view', 'views'],
	times: ['time', 'times'],
	presses: ['press', 'presses'],
	files: ['file', 'files']
};

export function figureWords(value: number, unit: Unit): string {
	if (unit === 'ms') return lengthWords(value);
	if (unit === 'bytes') return size(value) ?? '0 B';
	if (unit === 'minute_of_day') return timeWords(value);
	const noun = NOUNS[unit];
	if (noun) return counted(value, noun[0], noun[1]);
	return countWords(value);
}

export function saidOf(said: string | undefined, value: number, unit: Unit): string {
	return said ? said : figureWords(value, unit);
}

export function wordsOf(
	said: Iterable<{ value: number; said?: string }>,
	unit: Unit
): (value: number) => string {
	const known = new Map<number, string>();
	for (const one of said) if (one.said) known.set(one.value, one.said);
	return (value) => known.get(value) ?? figureWords(value, unit);
}
