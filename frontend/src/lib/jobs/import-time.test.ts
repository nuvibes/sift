/* The import's time is the row on Tasks and Activity that ends last, in that row's own words. */
import { describe, expect, it } from 'vitest';
import { CALCULATING_FIRST_FILES, MEASURING } from './calculating';
import { chores, passes, type JobsPage } from './family';
import { importTime } from './import-time';

type Family = JobsPage['families'][string];
type Chore = JobsPage['housekeeping'][number];

function page(
	families: Record<string, Partial<Family>>,
	download?: Partial<Chore>,
	over: Partial<JobsPage> = {}
): JobsPage {
	const label: Record<string, string> = {
		scan: 'Scan',
		generate: 'Generate',
		semantic: 'Smart Search'
	};
	return {
		jobs: download ? [{ type: 'download', state: 'running' }] : [],
		families: Object.fromEntries(
			Object.entries(families).map(([key, one]) => [
				key,
				{ label: label[key], types: [], on: true, ready: true, outstanding: 4, waiting: 4, ...one }
			])
		),
		housekeeping: download
			? [
					{
						job_type: 'download',
						label: 'Downloads',
						running: 1,
						outstanding: 1,
						failed: 0,
						...download
					}
				]
			: [],
		...over
	} as unknown as JobsPage;
}

const scan = { quick_seconds: 300, slow_seconds: 900 };
const generate = { quick_seconds: 900, slow_seconds: 2100 };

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
		const later = { quick_seconds: 86_400, slow_seconds: 172_800 };
		expect(importTime(page({ scan, semantic: later }))).toBe('About 5 to 15 minutes left');
		const idle = { outstanding: 0, waiting: 0, ...later };
		expect(importTime(page({ scan, generate: idle }))).toBe('About 5 to 15 minutes left');
	});

	it('says eco mode after the time, as the row does', () => {
		const slow = { stepping_back: true, turbo_mode: false };
		expect(importTime(page({ generate }, undefined, slow))).toBe(
			'About 15 to 35 minutes left, slower in eco mode'
		);
	});

	it.each([
		[
			'nothing has finished yet',
			{ time_unknown: CALCULATING_FIRST_FILES },
			CALCULATING_FIRST_FILES
		],
		['the pace is being measured', { time_unknown: MEASURING }, 'Calculating'],
		[
			'it waits for quiet hours',
			{ reason: 'Waiting for quiet hours.' },
			'Generate: Waiting for quiet hours'
		],
		['it is paused', { paused: true, reason: 'Paused.' }, 'Generate: Paused'],
		[
			'it cannot run',
			{ ready: false, problem: "ffmpeg isn't here." },
			"Generate: ffmpeg isn't here"
		]
	])('has no time, and says why, while %s', (_what, over, words) => {
		expect(importTime(page({ scan, generate: over }))).toBe(words);
	});

	it('leaves out a pass switched off, which holds no import up', () => {
		expect(importTime(page({ scan, generate: { ...generate, on: false } }))).toBe(
			'About 5 to 15 minutes left'
		);
	});

	it('counts a download on its way, and none that waits for somebody', () => {
		const said = page({}, { quick_seconds: 600, slow_seconds: 1200 });
		expect(importTime(said)).toBe('About 10 to 20 minutes left');
		expect(chores(said, 0)[0].when).toBe('About 10 to 20 minutes');
		expect(importTime({ ...said, jobs: [] })).toBeNull();
		expect(importTime(page({ scan }, {}))).toBe(CALCULATING_FIRST_FILES);
		expect(importTime(page({}, { running: 0, reason: 'Paused.' }))).toBe('Downloads: Paused');
	});

	it('says nothing before the page is read, or with nothing on its way', () => {
		expect(importTime(null)).toBeNull();
		expect(importTime(page({}))).toBeNull();
	});
});
