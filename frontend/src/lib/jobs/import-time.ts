// SPDX-License-Identifier: AGPL-3.0-or-later
/* How long the import has left, as the rows on Tasks and Activity say it: read off `passes` and
 * `chores`, so the line over a wall never says another time than they do. */
import { CALCULATING } from './calculating';
import { chores, passes, sayLeft, type ChoreView, type JobsPage, type Pass } from './family';
import { farEnd, wholeEnd } from './standing';

/* The passes a file goes through on its way in, first to last. */
const ON_THE_WAY_IN = ['scan', 'generate'];

interface Row {
	/** The row's time, or in its own words why it has none. */
	said: string;
	/** The far end of its time in seconds, which says the row that ends last; null with no time. */
	ends: number | null;
}

/* A row's time and its far end, or in its own words why it has none. */
function rowOf(one: Pass | ChoreView): Row {
	const ends = one.when === '' ? null : farEnd(wholeEnd(one.record));
	if (ends !== null) return { said: one.when, ends };
	const pace = 'pace' in one ? one.pace : null;
	if (one.when.startsWith(CALCULATING))
		return { said: pace?.startsWith(CALCULATING) ? pace : one.when, ends };
	return { said: `${one.title}: ${one.when || one.record.problem || one.now}`, ends };
}

function passRows(page: JobsPage): Row[] {
	return passes(page)
		.filter((one) => ON_THE_WAY_IN.includes(one.id) && one.record.state !== 'off')
		.filter((one) => one.record.state !== 'idle')
		.map(rowOf);
}

/* Downloads are a row of their own, and count only while one is on its way. */
function downloadRow(page: JobsPage): Row[] {
	const coming = page.jobs.some(
		(job) => job.type === 'download' && (job.state === 'queued' || job.state === 'running')
	);
	const row = coming ? chores(page, 0).find((one) => one.id === 'download') : undefined;
	return row ? [rowOf(row)] : [];
}

/**
 * The time left of the row that ends last ("About 15 to 35 minutes left"). While any of them has
 * no time the import has none, and this is that row's reason. Null with nothing on its way.
 */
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
