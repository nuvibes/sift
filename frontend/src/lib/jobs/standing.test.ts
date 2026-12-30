/* A lookup from the server's record to the words on Tasks and Activity. The type check holds every
 * value to having words; these hold the words. */
import { describe, expect, it } from 'vitest';
import { chores, doneOf, passes, startsSaid, type JobsPage } from './family';
import { endSaid, lastSaid, stateOf, UP_TO_DATE, wholeEnd, type TaskRecord } from './standing';
import { choreOf, held, later, noEnd, passOf, range, record } from './testing-records';

const NOW = 1_700_000_000;
const HOUR = 3600;

const word = (one: TaskRecord) => stateOf(one, NOW, true).word;
const tone = (one: TaskRecord) => stateOf(one, NOW, true).tone;

function pageOf(
	families: Record<string, JobsPage['families'][string]>,
	housekeeping: JobsPage['housekeeping'] = [],
	over: Partial<JobsPage> = {}
): JobsPage {
	return { jobs: [], families, housekeeping, ...over } as unknown as JobsPage;
}

describe("a task's state", () => {
	it.each([
		[record({ state: 'working', running: 1 }), 'In progress', 'accent'],
		[record({ state: 'working', running: 12 }), '12 in progress', 'accent'],
		// Between two of its tasks it is still at work.
		[record({ state: 'working', left: { coming: 40 } }), 'In progress', 'accent'],
		[record({ state: 'due', waiting: 3 }), 'Queued', 'plain'],
		[record(), UP_TO_DATE, 'good'],
		[record({ left: { on_request: 1200 } }), '1,200 files left', 'plain'],
		[record({ failed: { runs: 1, why: 'It broke.', retry_helps: true } }), '1 run failed', 'warn'],
		[record({ failed: { runs: 3, why: null, retry_helps: true } }), '3 runs failed', 'warn'],
		[record({ state: 'off' }), 'Turned off', 'plain'],
		[record({ state: 'cannot_run', problem: 'No models.' }), 'Blocked', 'warn']
	] as const)('is said in one word or two', (one, said, colour) => {
		expect([word(one), tone(one)]).toEqual([said, colour]);
	});

	it('says what holds it, each in its own words', () => {
		expect(word(held('paused'))).toBe('Paused');
		expect(word(held('quiet_hours'))).toBe('Waiting for quiet hours');
		expect(word(held('quiet_hours', { opens: '23:00' }))).toMatch(
			/^Waiting for quiet hours, which begin at 11 PM$/
		);
		expect(word(held('window'))).toBe('Waiting for quiet hours');
		expect(word(held('window', { opens: '23:00' }))).toBe(
			'Waiting for quiet hours, which begin at 11 PM'
		);
		expect(word(held('benchmark'))).toBe('Paused while Sift runs the benchmark');
		expect(word(held('database_check'))).toBe('Paused while Sift checks the database');
		expect(word(held('password'))).toBe('Blocked: enter your password to continue');
		expect(word(held('no_room'))).toBe('Blocked');
		expect(word(held('no_room', { room: '2 GB' }))).toBe(
			'Blocked: less than 2 GB free on the disk Sift works on'
		);
		expect(tone(held('paused'))).toBe('warn');
	});

	it('names the tasks ahead of it, past three of them the rest counted', () => {
		const behind = (tasks: string[]) => word(held('other_tasks', { tasks }));
		expect(behind(['Scan'])).toBe('Waiting for Scan');
		expect(behind(['Scan', 'Generate', 'Identify'])).toBe(
			'Waiting for Scan, Generate and Identify'
		);
		expect(behind(['Scan', 'Generate', 'Identify', 'Music'])).toBe(
			'Waiting for Scan, Generate and 2 more'
		);
	});

	it('says when a scheduled task starts, and what one with no fixed moment waits for', () => {
		const backup = later('schedule', { at: NOW + 14 * HOUR });
		expect([word(backup), tone(backup)]).toEqual(['Starts in 14 hours', 'plain']);
		expect(word(later('settling', { at: NOW + 60 }))).toBe(
			'Waiting for changes to the library to finish'
		);
		const folders = [
			{ id: 'a', name: 'Films' },
			{ id: null, name: 'Clips' }
		];
		const away = later('put_off', { said: 'Waiting for 2 library folders.', folders });
		expect([word(away), tone(away)]).toEqual(['Waiting for Films and Clips to answer', 'warn']);
		expect(
			word(later('put_off', { said: 'Waiting for other work on this library to finish.' }))
		).toBe('Waiting for other work on this library to finish');
	});
});

describe('when a task ends', () => {
	it('is a range, or the one reason there is none', () => {
		expect(endSaid(range(900, 2100))).toBe('about 15 to 35 minutes');
		expect(endSaid(range(900, 2100), true)).toBe('about 15 to 35 minutes, slower in eco mode');
		expect(endSaid(null)).toBeNull();
		expect(endSaid(range(900, 300))).toBe('Calculating: waiting for the first files to finish');
		expect(endSaid(noEnd('counting'))).toBe('Calculating: counting the files in your library');
		expect(endSaid(noEnd('measuring'))).toBe('Calculating');
		expect(endSaid(noEnd('stalled'))).toBe('Waiting for other work');
		expect(endSaid(noEnd('a_person'))).toBe('Waiting for the other person');
		expect(endSaid(noEnd('not_priced'))).toBe('');
	});

	it('is the end of the files still coming, where there are any', () => {
		const one = record({ ends: range(5, 30), with_the_read: range(1200, 2400) });
		expect(wholeEnd(one)).toEqual(range(1200, 2400));
		expect(wholeEnd(record({ ends: range(5, 30) }))).toEqual(range(5, 30));
	});
});

describe("a task's last run", () => {
	const ended = (
		outcome: NonNullable<TaskRecord['last']>['outcome'],
		seconds: number | null = 60
	) => lastSaid(record({ last: { ended_at: NOW - 2 * HOUR, seconds, outcome, said: null } }), NOW);

	it('says when and how it ended, and is not finished where it left some of its work', () => {
		expect(ended('done')).toBe('2 hours ago, 1 min');
		expect(ended('done', null)).toBe('2 hours ago');
		expect(ended('partly')).toBe('2 hours ago, with some work left');
		expect(ended('nothing_to_do')).toBe('2 hours ago, with nothing to do');
		expect(ended('no_longer_applies')).toBe('2 hours ago, no longer needed');
		expect(ended('failed')).toBe('2 hours ago, failed');
		expect(ended('canceled')).toBe('2 hours ago, canceled');
		expect(lastSaid(record(), NOW)).toBe('Never');
	});
});

describe('a pass as the line over a wall says it', () => {
	const generate = (standing: TaskRecord) =>
		passes(pageOf({ generate: passOf('Generate', standing) }), NOW)[0];

	it('keeps a long reason for no time apart from the word for it', () => {
		const counting = generate(record({ state: 'working', ends: noEnd('counting') }));
		expect([counting.when, counting.pace]).toEqual([
			'Calculating',
			'Calculating: counting the files in your library'
		]);
		const timed = generate(record({ state: 'working', ends: range(900, 2100) }));
		expect([timed.when, timed.pace]).toEqual(['About 15 to 35 minutes', null]);
	});

	it('is nothing before the page is read', () => {
		expect(passes(null)).toEqual([]);
		expect(chores(null, NOW)).toEqual([]);
	});

	it('says of a swap what it waits for, then its time', () => {
		const swap = (ends: TaskRecord['ends']) =>
			chores(
				pageOf({}, [choreOf('swap_session', 'Swaps', record({ state: 'working', ends }))]),
				NOW
			)[0].when;
		expect(swap(noEnd('a_person'))).toBe('Waiting for the other person');
		expect(swap(range(600, 1200))).toBe('About 10 to 20 minutes');
	});
});

describe('what starts the files nothing is queued for', () => {
	const some = record({ left: { on_request: 4, coming: 2 } });
	const coming = record({ left: { coming: 727 } });

	it('is the press for some and the import or quiet hours for the rest', () => {
		expect(startsSaid(some, 'work', false)).toBe(
			'4 start when you press Run now, 2 as files are imported.'
		);
		expect(startsSaid(some, 'press', false)).toBe('They start when you press Run now.');
		expect(startsSaid(some, undefined, false)).toBeNull();
		expect(startsSaid(coming, 'work', false)).toBe('They start as files are imported.');
		expect(startsSaid(coming, 'quiet', false)).toBe('They start during quiet hours.');
		expect(startsSaid(record({ left: { on_request: 1 } }), 'work', false)).toBe(
			'It starts when you press Run now.'
		);
		expect(startsSaid(record(), 'work', false)).toBeNull();
	});

	it('is said beside work under way of the files it does not reach', () => {
		const one = (on_request: number) =>
			startsSaid(
				record({ state: 'working', running: 1, left: { queued: 3, on_request } }),
				'work',
				false
			);
		expect([one(0), one(1), one(6349)]).toEqual([
			null,
			'1 more file starts when you press Run now.',
			'6,349 more files start when you press Run now.'
		]);
	});

	it('is nothing of a task that is off or cannot run', () => {
		for (const state of ['off', 'cannot_run'] as const)
			expect(startsSaid(record({ state, left: { on_request: 9 } }), 'work', false)).toBeNull();
	});
});

it('says a scan read so far and still to read while a folder is counted', () => {
	const scan = (left: number, unknown: 'counting' | 'measuring') =>
		doneOf(
			'scan',
			record({
				...{ state: 'working', done: 337_544, total: 337_544 + left, left: { queued: left } },
				ends: noEnd(unknown)
			})
		);
	expect(scan(620, 'counting')).toBe('337,544 files read, 620 still to read');
	expect(scan(0, 'counting')).toBe('337,544 files read');
	expect(scan(620, 'measuring')).toBe('337,544 of 338,164 files');
});
