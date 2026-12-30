// SPDX-License-Identifier: AGPL-3.0-or-later
/* How long the import has left, as the rows on Tasks and Activity say it: read off `passes` and
 * `chores`, so the line over a wall never says another time than they do. */
import { CALCULATING } from './calculating';
import { chores, passes, sayLeft, type JobsPage } from './family';

/* The passes a file goes through on its way in, first to last. */
const ON_THE_WAY_IN = ['scan', 'generate'];

interface Row {
	/** The row's time, or in its own words why it has none. */
	said: string;
	/** The far end of its time in seconds, which says the row that ends last; null with no time. */
	ends: number | null;
}

/** The far end of a time the server sent and the row shows. */
function endOf(
	declared: { quick_seconds?: number | null; slow_seconds?: number | null } | undefined,
	instead: string | null | undefined
): number | null {
	if (instead || typeof declared?.quick_seconds !== 'number') return null;
	return declared.slow_seconds ?? null;
}

function passRows(page: JobsPage): Row[] {
	return passes(page)
		.filter((one) => ON_THE_WAY_IN.includes(one.id) && !one.settingLink)
		.filter((one) => one.moving || one.when !== '')
		.map((one) => {
			const ends =
				one.allowed && one.when !== ''
					? endOf(page.families[one.id], page.families[one.id].time_unknown)
					: null;
			if (ends !== null) return { said: one.when, ends };
			if (one.when === CALCULATING) {
				return { said: one.pace?.startsWith(CALCULATING) ? one.pace : CALCULATING, ends };
			}
			const why = one.allowed ? one.when || one.now : (one.aside ?? one.now);
			return { said: `${one.title}: ${why}`, ends };
		});
}

/* Downloads are a row of their own, and count only while one is on its way. */
function downloadRow(page: JobsPage): Row[] {
	const coming = page.jobs.some(
		(job) => job.type === 'download' && (job.state === 'queued' || job.state === 'running')
	);
	const row = coming ? chores(page, 0).find((one) => one.id === 'download') : undefined;
	if (!row) return [];
	const declared = page.housekeeping.find((one) => one.job_type === 'download');
	const ends = row.when === '' ? null : endOf(declared, declared?.reason);
	const timed = ends !== null || row.when.startsWith(CALCULATING);
	return [{ said: timed ? row.when : `${row.title}: ${row.when || row.now}`, ends }];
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
