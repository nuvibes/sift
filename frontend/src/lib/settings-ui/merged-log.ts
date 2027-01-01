// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '$lib/api/schema';

type LogRecord = components['schemas']['LogLine'];

export type LogSource = 'library' | 'app';

export interface MarkedLine {
	line: LogRecord;
	from: LogSource;
}

export interface LogRead {
	lines: readonly LogRecord[];
	cut: boolean;
}

export function momentOf(line: LogRecord): number | null {
	if (!line.at) return null;
	const moment = Date.parse(line.at);
	return Number.isNaN(moment) ? null : moment / 1000;
}

function carried(lines: readonly LogRecord[]): number[] {
	let last = -Infinity;
	return lines.map((line) => {
		const own = momentOf(line);
		if (own !== null) last = own;
		return last;
	});
}

function floorOf(read: LogRead | null): number {
	if (!read || !read.cut) return -Infinity;
	const known = read.lines.map(momentOf).filter((one): one is number => one !== null);
	return known.length > 0 ? Math.min(...known) : -Infinity;
}

export function mergeLogs(library: LogRead, app: LogRead | null): MarkedLine[] {
	const floor = Math.max(floorOf(library), floorOf(app));
	const ours = carried(library.lines);
	const theirs = app ? carried(app.lines) : [];
	const appLines = app?.lines ?? [];
	const merged: MarkedLine[] = [];
	let a = 0;
	let b = 0;
	while (a < library.lines.length || b < appLines.length) {
		const takeLibrary = b >= appLines.length || (a < library.lines.length && ours[a] <= theirs[b]);
		if (takeLibrary) {
			if (ours[a] >= floor) merged.push({ line: library.lines[a], from: 'library' });
			a += 1;
		} else {
			if (theirs[b] >= floor) merged.push({ line: appLines[b], from: 'app' });
			b += 1;
		}
	}
	return merged;
}

export function newestFirst(merged: readonly MarkedLine[]): MarkedLine[] {
	const groups: { at: number; lines: MarkedLine[] }[] = [];
	const latest: Partial<Record<LogSource, MarkedLine[]>> = {};
	for (const one of merged) {
		const at = momentOf(one.line);
		const followed = latest[one.from];
		if (at === null && followed) {
			followed.push(one);
			continue;
		}
		const lines = [one];
		groups.push({ at: at ?? 0, lines });
		latest[one.from] = lines;
	}
	return groups
		.reverse()
		.sort((a, b) => b.at - a.at)
		.flatMap(({ lines }) => lines);
}
