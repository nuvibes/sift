/* The import's time is the row on Tasks and Activity that ends last, in that row's own words. */
import { describe, expect, it } from 'vitest';
import { chores, passes, type JobsPage } from './family';
import { importTime } from './import-time';
import type { TaskRecord } from './standing';
import { choreOf, held, noEnd, passOf, range, record } from './testing-records';

const LABEL = { scan: 'Scan', generate: 'Generate', semantic: 'Smart Search' };

function page(
	families: Partial<Record<keyof typeof LABEL, TaskRecord>>,
	download?: TaskRecord,
	over: Partial<JobsPage> = {}
): JobsPage {
	return {
		jobs: download ? [{ type: 'download', state: 'running' }] : [],
		families: Object.fromEntries(
			Object.entries(families).map(([key, one]) => [
				key,
				passOf(LABEL[key as keyof typeof LABEL], one)
			])
		),
		housekeeping: download ? [choreOf('download', 'Downloads', download)] : [],
		...over
	} as unknown as JobsPage;
}

const working = (quick: number, slow: number) =>
	record({ state: 'working', running: 1, ends: range(quick, slow) });
const scan = working(300, 900);
const generate = working(900, 2100);
const FIRST_FILES = 'Calculating: waiting for the first files to finish';

describe('the time left of an import', () => {
	it('is the time of the pass that ends last, whichever way round they are', () => {
		const said = page({ scan, generate });
		expect(importTime(said)).toBe('About 15 to 35 minutes left');
		expect(passes(said)[1].when).toBe('About 15 to 35 minutes');
		expect(importTime(page({ scan: generate, generate: scan }))).toBe(
			'About 15 to 35 minutes left'
		);
	});

	it('takes nothing from work that is not part of a file coming in', () => {
		expect(importTime(page({ scan, semantic: working(86_400, 172_800) }))).toBe(
			'About 5 to 15 minutes left'
		);
		expect(importTime(page({ scan, generate: record() }))).toBe('About 5 to 15 minutes left');
	});

	it('says eco mode after the time, as the row does', () => {
		const slow = { stepping_back: true, turbo_mode: false };
		expect(importTime(page({ generate }, undefined, slow))).toBe(
			'About 15 to 35 minutes left, slower in eco mode'
		);
	});

	it('is the end of the files still coming, not of the few queued now', () => {
		const one = record({ state: 'working', ends: range(5, 30), with_the_read: range(900, 2100) });
		expect(importTime(page({ generate: one }))).toBe('About 15 to 35 minutes left');
	});

	it.each([
		[
			'nothing has finished yet',
			record({ state: 'working', ends: noEnd('first_files') }),
			FIRST_FILES
		],
		[
			'the pace is being measured',
			record({ state: 'due', ends: noEnd('measuring') }),
			'Calculating'
		],
		['it waits for quiet hours', held('quiet_hours'), 'Generate: Waiting for quiet hours'],
		['it is paused', held('paused'), 'Generate: Paused'],
		[
			'it cannot run',
			record({ state: 'cannot_run', problem: "ffmpeg isn't here." }),
			"Generate: ffmpeg isn't here"
		]
	])('has no time, and says why, while %s', (_what, one, words) => {
		expect(importTime(page({ scan, generate: one }))).toBe(words);
	});

	it('leaves out a pass switched off, which holds no import up', () => {
		expect(importTime(page({ scan, generate: record({ state: 'off' }) }))).toBe(
			'About 5 to 15 minutes left'
		);
	});

	it('counts a download on its way, and none that waits for somebody', () => {
		const said = page({}, working(600, 1200));
		expect(importTime(said)).toBe('About 10 to 20 minutes left');
		expect(chores(said, 0)[0].when).toBe('About 10 to 20 minutes');
		expect(importTime({ ...said, jobs: [] })).toBeNull();
		expect(
			importTime(page({ scan }, record({ state: 'working', ends: noEnd('first_files') })))
		).toBe(FIRST_FILES);
		expect(importTime(page({}, held('paused')))).toBe('Downloads: Paused');
	});

	it('says nothing before the page is read, or with nothing on its way', () => {
		expect(importTime(null)).toBeNull();
		expect(importTime(page({}))).toBeNull();
	});
});
