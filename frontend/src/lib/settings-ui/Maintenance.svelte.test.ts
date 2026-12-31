/* The groups on Maintenance, drawn. */
import { flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';

import Maintenance from './Maintenance.svelte';
import { words as wordsOn } from '$lib/design/testing.svelte';

const ran = vi.hoisted(() => ({
	optimized: null as { freed: number; now: number } | null,
	extra: [] as object[],
	runs: {} as Record<string, object>,
	listing: null as object | null
}));

vi.mock('./tidy.svelte', () => ({
	Tidy: class {
		loading = false;
		loaded = true;
		anythingToDo = true;
		lastRun = null;
		lastSurveyed = null;
		surveying = false;
		busy = false;
		problem = null;
		optimized = ran.optimized;
		rebuildable = 3;
		restyleable = 0;
		rebuilding = null;
		restyling = false;
		worthDoing = [
			{
				name: 'orphans',
				title: 'Orphaned thumbnails',
				detail: 'Left behind.',
				noun: 'file',
				nouns: 'files',
				count: 4
			},
			{
				name: 'stale',
				title: 'Stale previews',
				noun: 'file',
				nouns: 'files',
				detail:
					'Out of date. Nothing reads them. Sift made them for an older setting. Removing them changes nothing.',
				count: 0
			},
			{
				name: 'aged',
				title: 'Aged pictures',
				noun: 'picture',
				nouns: 'pictures',
				detail: 'Counted long ago.',
				count: 7,
				stale: true,
				surveyed_at: 1
			},
			...ran.extra
		];
		runs = ran.runs;
		following = false;
		follow = async () => {};
		load = async () => {};
		survey = async () => {};
		listing = ran.listing;
		list = async () => {};
		moreFiles = async () => [];
	}
}));

vi.mock('$lib/jobs/tasks.svelte', () => ({
	taskList: {
		row: () => undefined,
		pressing: {},
		failed: false,
		ensure: async () => {},
		setWhen: async () => {}
	},
	pressTask: vi.fn(async () => true)
}));

vi.mock('$lib/settings-ui/settings-view', () => ({ showSettingsSection: vi.fn() }));

vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: vi.fn(async () => [
		{
			name: 'Maintenance',
			settings: [
				{
					key: 'quarantine.keep_days',
					value: 0,
					default: 0,
					label: 'Delete quarantined files after',
					help: "Files Sift couldn't import are kept in a folder of their own, so you can review them.",
					disclosure: 'Quarantined files are kept until you set a number of days.',
					minimum: 0,
					maximum: 3650,
					unit: 'days'
				}
			]
		}
	]),
	saveSettings: vi.fn()
}));

let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	ran.optimized = null;
	ran.extra = [];
	ran.runs = {};
	ran.listing = null;
	document.body.innerHTML = '';
});

/** Each group on the page, as its heading (or none) and the names of the rows it holds. */
async function groups(): Promise<{ heading: string | null; rows: string[] }[]> {
	drawn = mount(Maintenance, { target: document.body });
	flushSync();
	await tick();
	flushSync();
	return [...document.querySelectorAll('section.group')].map((group) => ({
		heading: group.querySelector(':scope > .section-heading')?.textContent?.trim() ?? null,
		rows: [...group.querySelectorAll('.row .name')].map((name) => name.textContent?.trim() ?? '')
	}));
}

describe('the groups on Maintenance', () => {
	it('keeps the count row and the tidyings it counts in one group', async () => {
		const cleanup = (await groups()).find((group) => group.heading === 'Cleanup');
		expect(cleanup?.rows).toEqual([
			'Count thumbnails and previews on disk',
			'Orphaned thumbnails',
			'Stale previews',
			'Aged pictures'
		]);
	});

	it('opens with the acts that delete nothing, and gives every group a heading', async () => {
		const drawnGroups = await groups();
		expect(drawnGroups[0]).toEqual({
			heading: 'Database, thumbnails and previews',
			rows: [
				'Optimize the database',
				'Generate all thumbnails again',
				'Generate all hover previews again'
			]
		});
		expect(drawnGroups.map((group) => group.heading)).not.toContain(null);
	});
});

describe('the Optimize row', () => {
	const note = async () => {
		await groups();
		const row = [...document.querySelectorAll('.row')].find(
			(one) => one.querySelector('.name')?.textContent?.trim() === 'Optimize the database'
		);
		return row?.querySelector('.note')?.textContent?.trim();
	};

	it('says what the database is now when a run freed nothing, a grown file included', async () => {
		ran.optimized = { freed: 0, now: 1_062_264_784 };
		expect(await note()).toMatch(
			/^There wasn't any space to free up\. The database is 1\.\d+ GB\.$/
		);
	});

	it('says what was freed and what the database is now', async () => {
		ran.optimized = { freed: 59_000_000, now: 1_003_000_000 };
		expect(await note()).toMatch(
			/^Freed up \d+(\.\d+)? MB\. The database is now \d+(\.\d+)? (MB|GB)\.$/
		);
	});
});

describe('the count row', () => {
	it('says when it last counted on its foot line, never stacked over its button', async () => {
		await groups();
		const row = document.querySelector<HTMLElement>('[id="maintenance.survey"]');
		expect(row?.querySelector('.foot')?.textContent?.trim()).toBe('Not counted yet');
		expect(row?.querySelector('.control .note'), 'the figure is back beside the button').toBeNull();
	});
});

describe('the rows that delete', () => {
	it('say how many as their value, and offer Delete, disabled at none', async () => {
		/* The count is the row's value and the verb is always the verb; a disabled button worded
		   as a sentence beside "None" would say the same thing twice. */
		await groups();
		const rows = [...document.querySelectorAll<HTMLElement>('.row')];
		const stale = rows.find((one) => one.querySelector('.name')?.textContent === 'Stale previews');
		const orphans = rows.find(
			(one) => one.querySelector('.name')?.textContent === 'Orphaned thumbnails'
		);
		expect(stale?.querySelector('.note')?.textContent).toBe('None');
		// The count says what it counts, in the noun its tidying declares.
		expect(orphans?.querySelector('.note')?.textContent).toBe('4 files');
		expect(wordsOn(stale?.querySelector('button'))).toBe('Delete');
		expect(stale?.querySelector('button')?.disabled).toBe(true);
		expect(orphans?.querySelector('button')?.disabled).toBe(false);
		expect(document.body.textContent).not.toContain('Nothing to delete');
	});

	it('do not delete from an old count, and say to count again', async () => {
		await groups();
		const aged = [...document.querySelectorAll<HTMLElement>('.row')].find(
			(one) => one.querySelector('.name')?.textContent === 'Aged pictures'
		);
		expect(aged?.querySelector('.note')?.textContent?.trim()).toMatch(
			/^7 pictures, counted .+\. Count again to delete\.$/
		);
		expect(aged?.querySelector('button')?.disabled).toBe(true);
	});

	it('draw every fold after the press of its own row, so Tab reaches the press first', async () => {
		await groups();
		const folds = [...document.querySelectorAll('.row summary')].filter((one) =>
			one.closest('.row')!.querySelector('.press button')
		);
		expect(folds.length).toBeGreaterThan(3);
		for (const fold of folds) {
			const press = fold.closest('.row')!.querySelector('.press button')!;
			const follows = press.compareDocumentPosition(fold) & Node.DOCUMENT_POSITION_FOLLOWING;
			expect(follows, fold.closest('.row')!.textContent ?? '').toBeTruthy();
		}
	});

	it('keep a long description to one sentence, the rest under More about this', async () => {
		await groups();
		const stale = [...document.querySelectorAll<HTMLElement>('.row')].find(
			(one) => one.querySelector('.name')?.textContent === 'Stale previews'
		);
		expect(stale?.querySelector('.help')?.textContent).toBe('Out of date.');
		const more = stale?.querySelector('details');
		expect(more?.querySelector('summary')?.textContent).toBe('More about this');
		expect(more?.textContent).toContain('Nothing reads them. Sift made them for an older setting.');
	});

	it('keeps how long quarantined files are kept, and no When for the sweep', async () => {
		/* The sweep is upkeep nobody times; the number of days is all a person sets about it. */
		await groups();
		await vi.waitFor(() =>
			expect(document.querySelector('[id="quarantine.keep_days"]')).not.toBeNull()
		);
		expect(document.querySelector('[id="tasks.quarantine-prune.when"]')).toBeNull();
	});

	it('says what quarantine is once, and ends on its own rows', async () => {
		/* The row's help says what the folder is; the group's sentence says what to do about it,
		   never the same sentence twice. */
		await groups();
		const row = await vi.waitFor(() => {
			const found = document.querySelector<HTMLElement>('[id="quarantine.keep_days"]');
			expect(found).not.toBeNull();
			return found!;
		});
		const group = row.closest('section.group');
		const lede = group?.querySelector('.lede')?.textContent ?? '';
		expect(row.textContent).toContain('kept in a folder of their own');
		expect(lede).not.toContain('kept in a folder of their own');
		/* One fold on the group, holding what the row says and what the sweep does. */
		const folds = [...(group?.querySelectorAll('details') ?? [])];
		expect(folds.map((one) => one.querySelector('summary')?.textContent)).toEqual([
			'More about this'
		]);
		expect(folds[0].closest('[id="quarantine.keep_days"]')).not.toBeNull();
		expect(folds[0].textContent).toContain(
			'More about this Quarantined files are kept until you set a number of days'
		);
		expect(folds[0].textContent).toContain(
			'After you choose a number of days, Sift deletes older quarantined files once a day during quiet hours.'
		);
		expect(document.body.textContent).not.toContain('Every copy saved to a device');
	});
});

describe('a row whose entries were in library folders', () => {
	const gone = {
		name: 'gone-files',
		title: 'Files gone from disk',
		detail: 'Gone. A scan looks for each file first.',
		lost: 'Their tags go with them.',
		noun: 'entry',
		nouns: 'entries',
		count: 69_770,
		places: [
			{ name: 'Pictures', count: 69_768, folder_id: 'pics' },
			{ name: 'Videos', count: 2 }
		],
		running: false
	};
	const row = () =>
		[...document.querySelectorAll<HTMLElement>('.row')].find(
			(one) => one.querySelector('.name')?.textContent === 'Files gone from disk'
		);

	it('says how many were in each, on the row and before the delete', async () => {
		// The confirm says what is deleted and what goes with it; where, and what these are, under it.
		ran.extra = [gone];
		await groups();
		// Which folders the count is in is folded under the row; the count stays beside Delete.
		expect(row()?.querySelector('.fold details')?.textContent).toContain(
			'69,768 in Pictures, 2 in Videos'
		);
		expect(row()?.querySelector('.fold details')?.hasAttribute('open')).toBe(false);
		row()?.querySelector<HTMLButtonElement>('button')?.click();
		flushSync();
		await vi.waitFor(() =>
			expect(document.querySelector('[role="alertdialog"] .consequence')?.textContent).toBe(
				'This permanently deletes 69,770 entries. Their tags go with them.'
			)
		);
		const folded = document.querySelector('[role="alertdialog"] details');
		expect(folded?.hasAttribute('open')).toBe(false);
		expect(folded?.textContent).toContain('Gone. A scan looks for each file first.');
		const dialog = document.querySelector('[role="alertdialog"]')!;
		expect(wordsOn(dialog)).toContain('69,768 in Pictures, 2 in Videos');
		expect(dialog.querySelector('a')?.getAttribute('href')).toContain('pics');
	});

	it('lists the files under the count before the delete, and says how many are in Hidden', async () => {
		ran.extra = [{ ...gone, count: 3, listed: true }];
		ran.listing = {
			name: 'gone-files',
			first: [
				{ kind: 'asset', id: 'a1', name: 'one.mp4' },
				{ kind: 'asset', id: 'a2', name: 'two.mp4' }
			],
			read: 2,
			unlisted: 1,
			next: null,
			failed: false
		};
		await groups();
		row()?.querySelector<HTMLButtonElement>('button')?.click();
		await vi.waitFor(() =>
			expect(document.querySelector('[role="alertdialog"] details.each')).not.toBeNull()
		);
		const dialog = document.querySelector('[role="alertdialog"]')!;
		expect([...dialog.querySelectorAll('details.each a')].map((one) => wordsOn(one))).toEqual([
			'one.mp4',
			'two.mp4'
		]);
		expect(wordsOn(dialog)).toContain("1 more is hidden, so its name doesn't");
	});

	it('says to unlock Hidden where no file can be named while Hidden is locked', async () => {
		ran.extra = [{ ...gone, count: 3, listed: true }];
		ran.listing = {
			name: 'gone-files',
			first: [],
			read: 0,
			unlisted: 0,
			next: null,
			needsUnlock: true,
			failed: false
		};
		await groups();
		row()?.querySelector<HTMLButtonElement>('button')?.click();
		await vi.waitFor(() =>
			expect(wordsOn(document.querySelector('[role="alertdialog"]')!)).toContain(
				"Unlock Hidden to see the files' names here. Sift can't tell what was hidden after its folder is gone."
			)
		);
		expect(document.querySelector('[role="alertdialog"] details.each')).toBeNull();
	});

	it('asks about one file by its name', async () => {
		ran.extra = [{ ...gone, count: 1, listed: true, places: [] }];
		ran.listing = {
			name: 'gone-files',
			first: [{ kind: 'asset', id: 'a1', name: 'one.mp4' }],
			read: 1,
			unlisted: 0,
			next: null,
			failed: false
		};
		await groups();
		row()?.querySelector<HTMLButtonElement>('button')?.click();
		await vi.waitFor(() =>
			expect(document.querySelector('[role="alertdialog"] .consequence')?.textContent).toBe(
				'This permanently deletes the entry for one.mp4. Their tags go with them.'
			)
		);
	});

	it('offers no second press while the task is under way, and says where to follow it', async () => {
		ran.extra = [{ ...gone, running: true }];
		await groups();
		expect(row()?.querySelector('button')?.disabled).toBe(true);
		expect(row()?.querySelector('.foot')?.textContent).toContain('Deleting in the background');
	});

	it('draws the task bar with its count and Time left while it runs', async () => {
		ran.extra = [{ ...gone, running: true }];
		ran.runs = {
			'gone-files': {
				jobId: 'j1',
				state: 'running',
				fraction: 0.4,
				note: 'Looked at 27,908 of 69,770 entries.',
				timeLeft: 'About 2 minutes left'
			}
		};
		await groups();
		expect(row()?.querySelector('[role="progressbar"]')).not.toBeNull();
		expect(row()?.querySelector('.foot')?.textContent).toContain(
			'Looked at 27,908 of 69,770 entries. About 2 minutes left.'
		);
	});

	it('says what the last run deleted and kept once it has ended', async () => {
		ran.extra = [gone];
		ran.runs = {
			'gone-files': {
				jobId: 'j1',
				state: 'done',
				fraction: 1,
				note: 'Deleted 69,768 entries. Kept 2: their folder did not answer.',
				timeLeft: null
			}
		};
		await groups();
		expect(row()?.querySelector('[role="progressbar"]')).toBeNull();
		expect(row()?.querySelector('.fold details')?.textContent).toContain(
			'Deleted 69,768 entries. Kept 2: their folder did not answer.'
		);
	});
});
