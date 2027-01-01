import { BYTE_UNITS } from '$lib/library/facts';

export interface Rung {
	unit: string;
	per: number;
	places: number;
}

const BYTE_LADDERS: Record<string, Rung[]> = Object.fromEntries(
	BYTE_UNITS.slice(0, -1).map((unit, at) => [
		unit,
		[
			{ unit, per: 1, places: 0 },
			{ unit: BYTE_UNITS[at + 1], per: 1000, places: 2 }
		]
	])
);

const LADDERS: Record<string, Rung[]> = {
	ms: [
		{ unit: 'ms', per: 1, places: 0 },
		{ unit: 'sec', per: 1000, places: 2 }
	],
	sec: [
		{ unit: 'sec', per: 1, places: 0 },
		{ unit: 'min', per: 60, places: 1 },
		{ unit: 'hours', per: 3600, places: 1 }
	],
	min: [
		{ unit: 'min', per: 1, places: 0 },
		{ unit: 'hours', per: 60, places: 1 }
	],
	days: [
		{ unit: 'days', per: 1, places: 0 },
		{ unit: 'weeks', per: 7, places: 1 }
	],
	'KB/s': [
		{ unit: 'KB/s', per: 1, places: 0 },
		{ unit: 'MB/s', per: 1000, places: 2 }
	],
	...BYTE_LADDERS
};

export function ladderFor(unit: string | undefined | null): Rung[] {
	if (!unit) return [];
	return LADDERS[unit] ?? [];
}

export function openingRung(rungs: Rung[]): Rung {
	if (rungs.length === 0) throw new Error('no rungs');
	return rungs[0];
}

export function toRung(value: number, rung: Rung): number {
	if (rung.per === 1) return value;
	const scaled = value / rung.per;
	const factor = 10 ** rung.places;
	return Math.round(scaled * factor) / factor;
}

export function fromRung(reading: number, rung: Rung): number {
	if (rung.per === 1) return Math.round(reading);
	return Math.round(reading * rung.per);
}
