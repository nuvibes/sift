// SPDX-License-Identifier: AGPL-3.0-or-later
import { ESTIMATING } from './estimating';
import { chores, passes, sayLeft, type ChoreView, type JobsPage, type Pass } from './family';
import { farEnd } from './standing';

const ON_THE_WAY_IN = ['scan', 'generate'];

interface Row {
	said: string;
	ends: number | null;
}

function rowOf(one: Pass | ChoreView): Row {
	const ends = one.when === '' ? null : farEnd(one.record.ends);
	if (ends !== null) return { said: one.when, ends };
	const pace = 'pace' in one ? one.pace : null;
	if (one.when.startsWith(ESTIMATING))
		return { said: pace?.startsWith(ESTIMATING) ? pace : one.when, ends };
	return { said: `${one.title}: ${one.when || one.record.problem || one.now}`, ends };
}

function passRows(page: JobsPage): Row[] {
	return passes(page)
		.filter((one) => ON_THE_WAY_IN.includes(one.id) && one.record.state !== 'off')
		.filter((one) => one.record.state !== 'idle')
		.map(rowOf);
}

function downloadRow(page: JobsPage): Row[] {
	const coming = page.jobs.some(
		(job) => job.type === 'download' && (job.state === 'queued' || job.state === 'running')
	);
	const row = coming ? chores(page, 0).find((one) => one.id === 'download') : undefined;
	return row ? [rowOf(row)] : [];
}

export function importTime(page: JobsPage | null): string | null {
	if (page === null) return null;
	const rows = [...passRows(page), ...downloadRow(page)];
	const untimed = rows.find((one) => one.ends === null);
	if (untimed) return untimed.said.replace(/\.$/, '');
	const last = rows.reduce<Row | null>(
		(late, one) => (late === null || (one.ends ?? 0) > (late.ends ?? 0) ? one : late),
		null
	);
	return last && sayLeft(last.said.charAt(0).toLowerCase() + last.said.slice(1));
}
