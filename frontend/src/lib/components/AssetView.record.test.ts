import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import AssetViewProbe, { showing, wentAway } from './AssetViewProbe.test.svelte';
import { api, ApiError } from '$lib/api/client';
import { rereadInterfaceState } from '$lib/shell/interface-state.svelte';
import { jobChanges, libraryChanges, recorded } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { pictureUp } from '$lib/design/testing-picture';

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, canSave: false } }));
vi.mock('$app/state', () => ({
	page: { route: { id: '/browse' }, url: new URL('http://localhost/browse'), state: {} }
}));

const served = vi.hoisted(() => ({
	detail: {} as Record<string, unknown>,
	fields: {
		subjects: {
			asset: [
				{
					key: 'title',
					subject: 'asset',
					label: 'Title',
					kind: 'text',
					shown: 'record',
					group: 'record',
					editable: true,
					imported: true,
					help: null,
					suggests: null,
					entry: null,
					links_to: null
				},
				{
					key: 'music',
					subject: 'asset',
					label: 'Music',
					kind: 'text',
					shown: 'record',
					group: 'record',
					editable: true,
					imported: true,
					help: null,
					suggests: null,
					entry: null,
					links_to: null
				},
				{
					key: 'filename',
					subject: 'asset',
					label: 'Filename',
					kind: 'filename',
					shown: 'record',
					group: 'record',
					editable: true,
					imported: false,
					help: null,
					suggests: null,
					entry: null,
					links_to: null
				},
				{
					key: 'container',
					subject: 'asset',
					label: 'Container',
					kind: 'word',
					shown: 'record',
					group: 'media',
					editable: false,
					imported: false,
					help: null,
					suggests: null,
					entry: null,
					links_to: null
				},
				{
					key: 'fps',
					subject: 'asset',
					label: 'Frame rate',
					kind: 'rate',
					shown: 'record',
					group: 'media',
					editable: false,
					imported: false,
					help: null,
					suggests: null,
					entry: null,
					links_to: null
				}
			]
		}
	},
	interface: {} as Record<string, string>,
	history: [] as Record<string, unknown>[],
	historyAsks: 0,
	historyFails: false,
	historyLimits: [] as (number | undefined)[],
	historyOffsets: [] as (number | undefined)[],
	people: [] as Record<string, unknown>[],
	collections: [] as Record<string, unknown>[],
	songs: [] as Record<string, unknown>[],
	filings: [] as Record<string, unknown>[],
	disagreements: [] as Record<string, unknown>[],
	disagreementAsks: [] as string[]
}));

const RUN_NOW_GROUPS = vi.hoisted(() => [
	{
		family: 'generate',
		label: 'Generate now',
		every: { key: 'generate:all', label: 'Generate all', help: '' },
		passes: [{ key: 'thumbnails', label: 'Thumbnails', help: '' }]
	},
	{
		family: 'identify',
		label: 'Identify now',
		every: { key: 'identify:all', label: 'Identify all', help: '' },
		passes: [{ key: 'faces', label: 'Faces', help: '' }]
	}
]);

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: { limit?: number; offset?: number } }) => {
			if (path === '/records/fields') return served.fields;
			if (path === '/settings/interface') return { state: served.interface };
			if (path.startsWith('/stash-boxes/disagreements/')) {
				served.disagreementAsks.push(path);
				return { disagreements: served.disagreements };
			}
			if (path.endsWith('/history')) {
				served.historyAsks += 1;
				served.historyLimits.push(options?.query?.limit);
				served.historyOffsets.push(options?.query?.offset);
				if (served.historyFails) throw new Error('no');
				const limit = options?.query?.limit ?? 50;
				const end = served.history.length - (options?.query?.offset ?? 0);
				return {
					items: served.history.slice(Math.max(0, end - limit), end),
					total: served.history.length
				};
			}
			if (path.endsWith('/people')) return served.people;
			if (path.endsWith('/filings')) return served.filings;
			if (path.endsWith('/tags')) return [];
			if (path.endsWith('/faces')) return { faces: [], looked: true };
			if (path === '/collections') return { items: served.collections };
			if (path === '/photo-sets') return { items: [] };
			if (path === '/songs') return { items: served.songs };
			if (path === '/importing/run-now') return { groups: RUN_NOW_GROUPS };
			if (path.startsWith('/assets/')) return { ...served.detail, id: path.split('/')[2] };
			return [];
		}),
		post: vi.fn(async () => ({ changed: 1, skipped: 0, reason: null })),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {
		status: number;
		detail?: string;
		constructor(status = 400, message = 'no', detail?: string) {
			super(message);
			this.status = status;
			this.detail = detail;
		}
	}
}));

function detail(over: Record<string, unknown> = {}) {
	return {
		id: 'a-1',
		media_type: 'image',
		filename: 'a-picture.jpg',
		original_filename: null,
		concealed: false,
		favorite: false,
		rating: null,
		hidden: false,
		hidden_here: false,
		shared: false,
		restricted: false,
		shared_here: false,
		restricted_here: false,
		added_at: 1_700_000_000,
		duration_ms: null,
		width: 1920,
		height: 1080,
		enriched: [],
		enriched_by: [],
		links: [],
		playback_repair: null,
		sprite: null,
		art: null,
		title: 'Golden hour',
		music: null,
		container: 'jpg',
		fps: null,
		...over
	};
}

let instance: ReturnType<typeof mount> | null = null;
let host: HTMLElement;

beforeEach(() => {
	rereadInterfaceState();
	showing.id = 'a-1';
	wentAway.ids.length = 0;
	vi.mocked(api.get).mockClear();
	vi.mocked(api.put).mockClear();
	vi.mocked(api.post).mockClear();
	vi.mocked(api.post).mockResolvedValue({ changed: 1, skipped: 0, reason: null });
	served.detail = detail();
	served.interface = {};
	served.history = [];
	served.historyAsks = 0;
	served.historyFails = false;
	served.historyLimits = [];
	served.historyOffsets = [];
	served.people = [];
	served.collections = [];
	served.songs = [];
	served.filings = [];
	served.disagreements = [];
	served.disagreementAsks = [];
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host.remove();
	vi.useRealTimers();
});

async function show({ picture = true } = {}): Promise<void> {
	if (!picture) vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
	host = document.createElement('div');
	document.body.appendChild(host);
	instance = mount(AssetViewProbe, { target: host });
	const drawn = () => (flushSync(), host.querySelector('[role="tablist"]') !== null);
	if (picture) {
		await vi.waitFor(() => expect(drawn(), 'no record yet').toBe(true));
		pictureUp(host);
		return;
	}
	for (let step = 0; step < 100 && !drawn(); step += 1) await vi.advanceTimersByTimeAsync(1);
	expect(drawn(), 'no record yet').toBe(true);
}

function theClockIsTheTests(): void {
	vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date', 'performance'] });
}

function strip(): string[] {
	return [...host.querySelectorAll('[role="tab"]')].map((one) => one.textContent?.trim() ?? '');
}

function pane(): HTMLElement {
	const open = [...host.querySelectorAll('[role="tabpanel"]')].find(
		(one) => !one.hasAttribute('inert')
	);
	if (!(open instanceof HTMLElement)) throw new Error('no pane is showing');
	return open;
}

function press(word: string): void {
	const tab = [...host.querySelectorAll('[role="tab"]')].find((one) =>
		one.textContent?.startsWith(word)
	);
	if (!(tab instanceof HTMLElement)) throw new Error(`there is no ${word} tab`);
	tab.click();
	flushSync();
}

function labels(): string[] {
	return [...pane().querySelectorAll('dt')].map((one) => one.textContent?.trim() ?? '');
}

function recordPuts() {
	return vi.mocked(api.put).mock.calls.filter(([path]) => !String(path).startsWith('/remote/'));
}

describe('the three panes', () => {
	it('splits the record by what the registry says each field is', async () => {
		await show();

		expect(labels()).toEqual(['Title', 'Music', 'Filename']);

		press('Media');

		expect(labels()).toEqual(['Container']);
	});

	it('counts what is filled in, not what is declared', async () => {
		await show();

		expect(strip()).toEqual(['About2', 'Media1', 'History']);
	});

	it('reads the panel immediately when the picture cannot be drawn, not after the wait', async () => {
		await show({ picture: false });
		const panelReads = () =>
			vi.mocked(api.get).mock.calls.filter(([path]) => String(path).endsWith('/people')).length;
		expect(panelReads(), 'the panel read before the picture').toBe(0);

		const picture = host.querySelector('.swipe img, .swipe canvas, .swipe video');
		expect(picture, 'no picture drawn').not.toBeNull();
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => new Response(null, { status: 404 }))
		);
		try {
			picture!.dispatchEvent(new Event('error'));
			flushSync();
			expect(panelReads(), 'a picture that failed held the panel for the whole wait').toBe(1);
			await Promise.resolve();
		} finally {
			vi.unstubAllGlobals();
		}
	});

	it('wears no history number until the thread answers, then its total', async () => {
		served.history = [1, 2, 3].map((at) => ({
			kind: 'added',
			what: 'Added from a folder',
			actor: 'sift',
			actor_name: null,
			detail: [],
			at,
			reversed: false,
			undo: null
		}));

		await show({ picture: false });
		expect(strip()).toEqual(['About2', 'Media1', 'History']);
		expect(served.historyAsks).toBe(0);

		expect(pictureUp(host)).toBe(true);
		await vi.waitFor(() => {
			flushSync();
			expect(strip()).toEqual(['About2', 'Media1', 'History3']);
		});
		expect(served.historyAsks).toBe(1);
	});

	it('draws every record field, filled or not, and only the facts the file answers', async () => {
		await show();

		expect(labels()).toContain('Music');

		press('Media');

		expect(labels()).not.toContain('Frame rate');
	});
});

describe('a file nothing can compare', () => {
	it('says so where the rest of what was measured off the file is said', async () => {
		served.detail = detail({
			fingerprint_verdict: "It wouldn't open."
		});

		await show();
		press('Media');

		expect(pane().textContent).toContain(
			"Sift couldn't process this file, so it can't find duplicates of it"
		);
		expect(pane().textContent).toContain("It wouldn't open.");
	});

	it('and says nothing at all about an ordinary file', async () => {
		await show();
		press('Media');

		expect(pane().textContent).not.toContain(
			"Sift couldn't process this file, so it can't find duplicates of it"
		);
	});
});

describe('the invitation on an empty field', () => {
	it('opens the form on the field that was pressed', async () => {
		await show();
		const add = [...pane().querySelectorAll('button')].find(
			(one) => one.getAttribute('aria-label') === 'Add Music'
		);
		if (!add) throw new Error('nothing invites a value');

		add.click();
		flushSync();

		expect(pane().querySelector('form')?.getAttribute('aria-label')).toBe('File info');
		expect(pane().querySelectorAll('.edit-marks input')).toHaveLength(1);
		await vi.waitFor(() =>
			expect((document.activeElement as HTMLElement | null)?.id.endsWith('-music-box')).toBe(true)
		);
	});

	it('sends that one field alone from its tick, so nothing else is written back', async () => {
		await show();
		(pane().querySelector('button[aria-label="Add Music"]') as HTMLButtonElement).click();
		flushSync();
		const box = pane().querySelector('.edit-marks input') as HTMLInputElement;
		box.value = 'A tune';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		(pane().querySelector('button[aria-label="Save Music"]') as HTMLButtonElement).click();

		await vi.waitFor(() => expect(vi.mocked(api.put)).toHaveBeenCalled());
		expect(vi.mocked(api.put)).toHaveBeenCalledWith('/assets/a-1', { body: { music: 'A tune' } });
	});

	it('closes the other two panes while the boxes are up', async () => {
		await show();
		pressEdit();

		const shut = [...host.querySelectorAll('[role="tab"]')].filter(
			(one) => (one as HTMLButtonElement).disabled
		);
		expect(shut.map((one) => one.textContent?.trim())).toEqual(['Media1', 'History']);
	});

	it("stands Edit at the row's start, and Save and Cancel in its place at the row's end", async () => {
		await show();
		const line = () =>
			[...host.querySelectorAll('.fold.section .heading-line')].find((one) =>
				one.textContent?.includes('File info')
			);
		const at = (end: '.leading' | '.actions') =>
			[...(line()?.querySelectorAll<HTMLButtonElement>(`:scope > ${end} button`) ?? [])].map(words);

		expect(at('.leading')).toEqual(['Edit']);
		expect(at('.actions')).toEqual([]);

		pressEdit();
		expect(at('.leading'), 'Edit stayed up beside Cancel and Save').toEqual([]);
		expect(at('.actions')).toEqual(['Cancel', 'Save']);

		const cancel = [...(line()?.querySelectorAll<HTMLButtonElement>('.actions button') ?? [])].find(
			(one) => words(one) === 'Cancel'
		);
		cancel?.click();
		flushSync();
		expect(at('.leading')).toEqual(['Edit']);
		expect(at('.actions')).toEqual([]);
	});
});

describe('what happened to the file', () => {
	it('is not asked for until its pane is opened, and then only once', async () => {
		served.history = [
			{
				kind: 'added',
				what: 'Added from Holiday',
				actor: 'sift',
				actor_name: null,
				detail: [],
				at: 1,
				reversed: false,
				undo: null
			}
		];
		await show({ picture: false });

		expect(served.historyAsks).toBe(0);

		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Added from')) throw new Error('not read yet');
		});
		press('About');
		press('History');

		expect(served.historyAsks).toBe(1);
	});

	it('says so when it cannot be read, and asks again on the next press', async () => {
		served.historyFails = true;
		await show();

		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes("Sift couldn't load this file's history"))
				throw new Error('no word yet');
		});

		served.historyFails = false;
		press('About');
		press('History');

		expect(served.historyAsks).toBe(2);
	});
});

describe('where a stash-box disagrees with the file', () => {
	it('is drawn at the top of the History pane, with both answers, as on a person', async () => {
		served.disagreements = [
			{
				subject: 'asset',
				local_id: 'a-1',
				name: 'a-picture.jpg',
				box_id: 'b-1',
				box_name: 'StashDB',
				key: 'title',
				mine: 'Golden hour',
				theirs: 'Blue hour'
			}
		];
		await show();

		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Blue hour')) throw new Error('not drawn yet');
		});

		expect(served.disagreementAsks).toEqual(['/stash-boxes/disagreements/asset/a-1']);
		const words = pane().textContent ?? '';
		expect(words).toContain('One field StashDB disagrees with');
		expect(words).toContain('Keep yours');
		expect(words).toContain('Use theirs');
	});

	it('marks the History tab before it is opened, from the count the file arrives with', async () => {
		served.detail = detail({ disagreements: 2, disagreement_boxes: ['StashDB'] });
		await show();

		const history = [...host.querySelectorAll('[role="tab"]')].find((one) =>
			one.textContent?.includes('History')
		);
		expect(history?.querySelector('.attention')).not.toBeNull();
		expect(history?.querySelector('[aria-label="2 fields StashDB disagrees with"]')).not.toBeNull();
	});
});

describe('the file moving under an open pane', () => {
	it("asks for the new file's history without waiting for its picture", async () => {
		await show({ picture: false });
		press('History');
		await vi.advanceTimersByTimeAsync(1);
		expect(served.historyAsks).toBe(1);

		showing.id = 'a-2';
		flushSync();

		expect(vi.mocked(api.get)).toHaveBeenCalledWith('/assets/a-2/history', expect.anything());
	});

	it("reads the new file's history rather than leaving the old events up", async () => {
		served.history = [
			{
				kind: 'added',
				what: 'Added from the first file',
				actor: 'sift',
				actor_name: null,
				detail: [],
				at: 1,
				reversed: false,
				undo: null
			}
		];
		await show();
		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('the first file')) throw new Error('not read yet');
		});

		served.history = [
			{
				kind: 'added',
				what: 'Added from the second file',
				actor: 'sift',
				actor_name: null,
				detail: [],
				at: 2,
				reversed: false,
				undo: null
			}
		];
		showing.id = 'a-2';

		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('the second file')) throw new Error('still the old one');
		});
		expect(served.historyAsks).toBe(2);
		expect(pane().textContent).not.toContain('the first file');
	});

	it('draws what happened NEWEST first, the oldest at the bottom', async () => {
		served.history = [
			{
				kind: 'added',
				what: 'Added first',
				actor: 'sift',
				actor_name: null,
				detail: [],
				at: 1,
				reversed: false,
				undo: null
			},
			{
				kind: 'renamed',
				what: 'Renamed last',
				actor: 'sift',
				actor_name: null,
				detail: [],
				at: 2,
				reversed: false,
				undo: null
			}
		];
		await show();

		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Renamed last')) throw new Error('not read yet');
		});

		const said = pane().textContent ?? '';
		expect(said.indexOf('Renamed last')).toBeLessThan(said.indexOf('Added first'));
	});
});

function line(what: string, at: number): Record<string, unknown> {
	return {
		kind: 'edited',
		what,
		actor: 'sift',
		actor_name: null,
		detail: [],
		at,
		reversed: false,
		undo: null
	};
}

describe('a write made while the pane is open', () => {
	it('reads the thread again, without blanking it, when this tab writes something', async () => {
		served.history = [line('Added from the library', 1)];
		await show();
		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Added from the library')) throw new Error('not read yet');
		});

		served.history = [line('Added from the library', 1), line('Put in Shelf One', 2)];
		recorded.changed();
		flushSync();
		expect(pane().textContent).toContain('Added from the library');

		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Put in Shelf One')) throw new Error('not re-read');
		});
		expect(served.historyAsks).toBe(2);
	});

	it('costs nothing for a file whose history was never opened', async () => {
		await show({ picture: false });
		recorded.changed();
		await vi.advanceTimersByTimeAsync(400);
		expect(served.historyAsks).toBe(0);
	});

	it('reads itself once for a burst of bells, whichever bell rang', async () => {
		served.history = [line('Added from the library', 1)];
		await show();
		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Added from the library')) throw new Error('not read yet');
		});
		const before = served.historyAsks;
		theClockIsTheTests();

		for (const bell of [libraryChanges, jobChanges, recorded, libraryChanges, jobChanges]) {
			bell.changed();
			flushSync();
			await vi.advanceTimersByTimeAsync(60);
		}
		await vi.advanceTimersByTimeAsync(600);

		expect(served.historyAsks - before).toBe(1);
	});

	it('reads itself at most once a second while the library keeps ringing', async () => {
		served.history = [line('Added from the library', 1)];
		await show();
		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Added from the library')) throw new Error('not read yet');
		});
		const before = served.historyAsks;
		theClockIsTheTests();

		for (let rung = 0; rung < 6; rung += 1) {
			libraryChanges.changed();
			flushSync();
			await vi.advanceTimersByTimeAsync(300);
		}
		await vi.advanceTimersByTimeAsync(1200);

		expect(served.historyAsks - before).toBeGreaterThanOrEqual(1);
		expect(served.historyAsks - before).toBeLessThanOrEqual(3);
	});
});

describe('Show earlier, at the cut end of a long history', () => {
	it('is offered while the server holds more, says how many, and asks for them', async () => {
		served.history = Array.from({ length: 60 }, (_, at) => line(`Event ${at}`, at));
		await show();
		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Event 59')) throw new Error('not read yet');
		});
		expect(served.historyLimits).toEqual([50]);
		expect(strip()).toContain('History60');

		const earlier = [...pane().querySelectorAll('button')].find((one) =>
			one.textContent?.includes('Show 10 earlier')
		);
		if (!(earlier instanceof HTMLElement)) throw new Error('no Show earlier');
		expect(
			earlier.compareDocumentPosition(pane().querySelector('li') as Node) &
				Node.DOCUMENT_POSITION_PRECEDING
		).toBeTruthy();

		earlier.click();
		await vi.waitFor(() => {
			flushSync();
			if (served.historyAsks < 2) throw new Error('not asked');
		});
		expect(served.historyLimits).toEqual([50, 50]);
		expect(served.historyOffsets).toEqual([undefined, 50]);
		await vi.waitFor(() => {
			flushSync();
			const still = [...pane().querySelectorAll('button')].some((one) =>
				one.textContent?.includes('earlier')
			);
			if (still) throw new Error('still offered');
		});
		expect(pane().textContent).toContain('Event 0');
	});

	it('is not offered for a history of exactly one page', async () => {
		served.history = Array.from({ length: 50 }, (_, at) => line(`Event ${at}`, at));
		await show();
		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Event 49')) throw new Error('not read yet');
		});
		expect(pane().textContent).not.toContain('earlier');
		expect(strip()).toContain('History50');
	});

	it('is not offered for a history shorter than a page', async () => {
		served.history = [line('Only one', 1)];
		await show();
		press('History');
		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('Only one')) throw new Error('not read yet');
		});
		expect(pane().textContent).not.toContain('Show earlier');
	});
});

describe("the pane, which is this opening's and not the account's", () => {
	it('opens on About however the account left it', async () => {
		served.interface = { 'popout.record_tab': 'media' };
		await show();

		expect(labels()).toEqual(['Title', 'Music', 'Filename']);
	});

	it('holds the pane while the file moves under it, which is where the habit really is', async () => {
		await show();

		press('Media');
		showing.id = 'a-2';
		await vi.waitFor(() => {
			flushSync();
			if (!labels().includes('Container')) throw new Error('not on Media any more');
		});
	});

	it('writes nothing to the account when a pane is pressed', async () => {
		await show();

		press('Media');

		expect(recordPuts()).toHaveLength(0);
	});
});

describe("the fold on the file's own row", () => {
	function toggle(): HTMLButtonElement {
		const found = host.querySelector<HTMLButtonElement>('.acts > button[aria-expanded]');
		if (!found) throw new Error('there is no Expand control');
		return found;
	}

	async function shown(): Promise<void> {
		host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(AssetViewProbe, { target: host });
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.acts')) throw new Error('nothing drawn yet');
		});
		pictureUp(host);
	}

	it('opens showing everything, and says so where it can be heard', async () => {
		await show();

		expect(toggle().textContent).toContain('Collapse');
		expect(toggle().getAttribute('aria-expanded')).toBe('true');
		expect(toggle().previousElementSibling?.classList.contains('named')).toBe(true);
		expect(toggle().nextElementSibling?.classList.contains('ends')).toBe(true);
		expect(toggle().closest('.section-heading')).toBeNull();
		const controls = toggle().getAttribute('aria-controls');
		expect(host.querySelector(`#${controls}`)?.querySelector('[role="tablist"]')).not.toBeNull();
	});

	it('folds everything under the row away, and remembers it for the account', async () => {
		await show();

		toggle().click();
		flushSync();

		expect(toggle().textContent).toContain('Expand');
		expect(toggle().getAttribute('aria-expanded')).toBe('false');
		expect(vi.mocked(api.put)).toHaveBeenCalledWith('/settings/interface', {
			body: { state: { 'popout.expanded': 'shut' } }
		});
	});

	it('opens folded for an account that left it that way', async () => {
		served.interface = { 'popout.expanded': 'shut' };
		await shown();

		await vi.waitFor(() => {
			flushSync();
			if (toggle().getAttribute('aria-expanded') !== 'false') throw new Error('still open');
		});
	});
});

function words(one: Element): string {
	return (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
}

describe('the sections under the picture', () => {
	const KEYS = ['sift.file.fold.enrichment', 'sift.file.fold.record'];
	beforeEach(() => KEYS.forEach((key) => localStorage.removeItem(key)));
	afterEach(() => KEYS.forEach((key) => localStorage.removeItem(key)));

	function arrow(section: string): HTMLButtonElement {
		const found = [
			...host.querySelectorAll<HTMLButtonElement>('.section-heading button[aria-expanded]')
		].find((one) => (one.getAttribute('aria-label') ?? words(one)) === section);
		if (!found) throw new Error(`${section} has no arrow`);
		return found;
	}

	function headings(): string[] {
		return [...host.querySelectorAll('.under .section-heading h3')].map(words);
	}

	it('heads what the file is filed under as Enrichment, first, and folds it', async () => {
		served.people = [{ id: 'p-1', name: 'Esme Wrenfield' }];
		await show();
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.entities')) throw new Error('no rows yet');
		});

		expect(headings()[0]).toBe('Enrichment');
		expect(headings()).not.toContain('About this file');
		expect(arrow('Enrichment').getAttribute('aria-expanded')).toBe('true');

		arrow('Enrichment').click();
		flushSync();

		expect(arrow('Enrichment').getAttribute('aria-expanded')).toBe('false');
		await vi.waitFor(() => expect(host.querySelector('.entities')).toBeNull());
		expect(localStorage.getItem('sift.file.fold.enrichment')).toBe('no');
	});

	it('folds the record, takes Edit with it, and closes a form it folds away', async () => {
		await show();
		const edit = () =>
			[...host.querySelectorAll('button')].find((one) => one.textContent?.trim().endsWith('Edit'));
		const save = () =>
			[...host.querySelectorAll('button')].find((one) => one.textContent?.trim().endsWith('Save'));
		edit()?.click();
		flushSync();
		expect(save()).toBeDefined();

		arrow('File info').click();
		flushSync();

		await vi.waitFor(() => expect(host.querySelector('[role="tablist"]')).toBeNull());
		expect(save()).toBeUndefined();
		expect(edit()).toBeUndefined();
		expect(localStorage.getItem('sift.file.fold.record')).toBe('no');

		arrow('File info').click();
		flushSync();
		expect(save()).toBeUndefined();
		expect(edit()).toBeDefined();
	});

	it('opens a section shut where this browser left it shut', async () => {
		localStorage.setItem('sift.file.fold.record', 'no');
		await shown();
		await vi.waitFor(() => {
			flushSync();
			arrow('File info');
		});

		expect(arrow('File info').getAttribute('aria-expanded')).toBe('false');
		expect(host.querySelector('[role="tablist"]')).toBeNull();
	});

	async function shown(): Promise<void> {
		host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(AssetViewProbe, { target: host });
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.acts')) throw new Error('nothing drawn yet');
		});
		pictureUp(host);
	}
});

describe('run task on the file', () => {
	function row(named: string): HTMLElement | undefined {
		return [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
			(one) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim() === named
		);
	}

	async function open(named: string): Promise<void> {
		const found = await vi.waitFor(() => {
			flushSync();
			const one = row(named);
			if (!one) throw new Error(`no row "${named}"`);
			return one;
		});
		found.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }));
		found.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, button: 0 }));
		found.click();
		flushSync();
	}

	async function pressFaces(pass = 'Faces'): Promise<void> {
		const door = host.querySelector<HTMLButtonElement>('[aria-label="Options for this file"]');
		if (!door) throw new Error('the file has no menu');
		door.click();
		await open('Run task');
		await open('Identify now');
		await open(pass);
	}

	it("runs the stage's every pass in one request and says the server's one sentence", async () => {
		const said = vi.spyOn(toasts, 'show');
		const before = vi.mocked(api.post).getMockImplementation();
		vi.mocked(api.post).mockImplementation(async (path: string) => {
			if (path === '/assets/run') return { said: 'Identifying 1 file: faces.' };
			return { changed: 1, skipped: 0, reason: null };
		});
		await show();

		await pressFaces('Identify all');

		await vi.waitFor(() => expect(said).toHaveBeenCalledWith('Identifying 1 file: faces.'));
		const runs = vi.mocked(api.post).mock.calls.filter(([path]) => path === '/assets/run');
		expect(runs).toEqual([['/assets/run', { body: { run: 'identify:all', asset_ids: ['a-1'] } }]]);
		said.mockRestore();
		if (before) vi.mocked(api.post).mockImplementation(before);
	});

	it('asks for the pass on this file and says what the server started', async () => {
		const said = vi.spyOn(toasts, 'show');
		const before = vi.mocked(api.post).getMockImplementation();
		vi.mocked(api.post).mockImplementation(async (path: string) => {
			if (path === '/assets/run') return { said: 'Looking for faces in 1 file.' };
			return { changed: 1, skipped: 0, reason: null };
		});
		await show();

		await pressFaces();

		await vi.waitFor(() => expect(said).toHaveBeenCalledWith('Looking for faces in 1 file.'));
		expect(vi.mocked(api.post)).toHaveBeenCalledWith('/assets/run', {
			body: { run: 'faces', asset_ids: ['a-1'] }
		});
		expect(row('Look for faces again'), 'the one-off row is gone').toBeUndefined();
		said.mockRestore();
		if (before) vi.mocked(api.post).mockImplementation(before);
	});

	it("shows the server's own sentence when it refuses", async () => {
		const said = vi.spyOn(toasts, 'show');
		const before = vi.mocked(api.post).getMockImplementation();
		vi.mocked(api.post).mockImplementation(async (path: string) => {
			if (path === '/assets/run') {
				throw new ApiError(
					409,
					'no',
					'There was nothing to compress, so no task started: this file is already waiting for it.'
				);
			}
			return { changed: 1, skipped: 0, reason: null };
		});
		await show();

		await pressFaces();

		await vi.waitFor(() =>
			expect(said).toHaveBeenCalledWith(
				'There was nothing to compress, so no task started: this file is already waiting for it.',
				{ tone: 'error', failure: expect.anything() }
			)
		);
		said.mockRestore();
		if (before) vi.mocked(api.post).mockImplementation(before);
	});
});

describe('deleting the file that is open', () => {
	async function menuRows(): Promise<string[]> {
		const door = host.querySelector<HTMLButtonElement>(
			'[aria-label="Options for this file"], button[aria-label="Options for this file"]'
		);
		if (!door) throw new Error('the file has no menu');
		door.click();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('[role="menu"]')) throw new Error('the menu has not opened');
		});
		return [...document.querySelectorAll('[role="menu"] [role="menuitem"]')].map(
			(one) => one.textContent?.trim() ?? ''
		);
	}

	it('offers Remove, and offers it LAST', async () => {
		await show();

		const rows = await menuRows();

		expect(rows.some((row) => row.includes('Remove'))).toBe(true);
		expect(rows[rows.length - 1]).toContain('Remove');
	});

	it('puts Remove in a group of its own, the way every destructive row in the app is fenced', async () => {
		await show();

		await menuRows();

		const groups = [...document.querySelectorAll('[role="menu"] .menu-group')];
		const last = groups.at(-1);
		expect(last?.querySelectorAll('[role="menuitem"]')).toHaveLength(1);
		expect(last?.textContent).toContain('Remove');
		expect(last?.querySelector('.menu-separator')).not.toBeNull();
	});

	it('offers the three enrichment rows the same file offers on its tile', async () => {
		await show();

		const rows = await menuRows();

		for (const word of ['Auto-enrich', 'Enrich', "Don't enrich"]) {
			expect(
				rows.some((row) => row.includes(word)),
				`${word} is missing`
			).toBe(true);
		}
	});

	it('tells its frame the file has gone, rather than re-reading it into a 404', async () => {
		await show();

		const rows = await menuRows();
		const del = [...document.querySelectorAll<HTMLElement>('[role="menu"] [role="menuitem"]')][
			rows.length - 1
		];
		del.click();

		const confirm = await vi.waitFor(() => {
			flushSync();
			const found = [...document.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
				['Remove from Sift', 'Delete from disk'].includes(one.textContent?.trim() ?? '')
			);
			if (!found) throw new Error('nothing to agree to yet');
			return found;
		});
		confirm.click();

		await vi.waitFor(() => {
			flushSync();
			expect(wentAway.ids).toEqual(['a-1']);
		});
	});
});

describe('the Filename box, which is the one field that touches the disk', () => {
	async function openTheBoxes(): Promise<void> {
		await show();
		pressEdit();
	}

	function box(key: string): HTMLInputElement {
		const found = [...pane().querySelectorAll('input')].find((one) =>
			one.id.endsWith(`-${key}-box`)
		);
		if (!(found instanceof HTMLInputElement)) throw new Error(`there is no ${key} box`);
		return found;
	}

	function type(key: string, words: string): void {
		const into = box(key);
		into.value = words;
		into.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
	}

	function posted(): string[] {
		return vi.mocked(api.post).mock.calls.map((call) => String(call[0]));
	}

	function refuseTheRename(said: string): void {
		vi.mocked(api.post).mockImplementation((async (path: string) => {
			if (path.endsWith('/rename')) throw new ApiError(409, 'no', said);
			return { changed: 1, skipped: 0, reason: null };
		}) as unknown as typeof api.post);
	}

	async function saveTheBoxes(): Promise<void> {
		const save = host.querySelector('button[type="submit"]');
		if (!(save instanceof HTMLElement)) throw new Error('there is no Save');
		save.click();
		await vi.waitFor(() => {
			flushSync();
			if (recordPuts().length === 0) throw new Error('nothing was written yet');
		});
	}

	it('sends a changed name to the rename route and leaves it out of the record', async () => {
		await openTheBoxes();

		type('filename', 'sunset-walk.jpg');
		await saveTheBoxes();

		const body = recordPuts()[0][1]?.body as Record<string, unknown>;
		expect(body).not.toHaveProperty('filename');
		expect(api.post).toHaveBeenCalledWith('/assets/a-1/rename', {
			body: { name: 'sunset-walk.jpg' }
		});
	});

	it('does not rename a file to the name it already has', async () => {
		await openTheBoxes();

		type('music', 'Something quiet');
		await saveTheBoxes();

		expect(posted()).not.toContain('/assets/a-1/rename');
	});

	it('writes the other fields first, so a refused rename does not take them with it', async () => {
		refuseTheRename('There is already something called that.');
		await openTheBoxes();

		type('music', 'Something quiet');
		type('filename', 'taken.jpg');
		await saveTheBoxes();

		const body = recordPuts()[0][1]?.body as Record<string, unknown>;
		expect(body.music).toBe('Something quiet');
	});

	it('shows the refusal in the words the server wrote, with the boxes still up', async () => {
		refuseTheRename('There is already something called that.');
		await openTheBoxes();

		type('filename', 'taken.jpg');
		await saveTheBoxes();

		await vi.waitFor(() => {
			flushSync();
			if (!pane().textContent?.includes('There is already something called that.'))
				throw new Error('the refusal is not on screen');
		});
		expect(pane().querySelector('form')).not.toBeNull();
		expect(box('filename').value).toBe('taken.jpg');
	});
});

describe('the chips under the file', () => {
	it("draw a person and a collection on the address that names each one's cover", async () => {
		served.people = [
			{ id: 'p-1', name: 'Neve Arbogast', cover_asset_id: 'a-9', cover_at_ms: null, art: 'st' }
		];
		served.collections = [
			{ id: 'c-1', name: 'Shelf', cover_upload_id: 'u-4', cover_asset_id: null, art: 'st' }
		];
		await show();
		await vi.waitFor(() => {
			flushSync();
			const sources = [...host.querySelectorAll('img')].map((one) => one.getAttribute('src'));
			expect(sources).toContain('/api/people/p-1/cover?v=st.a-9');
			expect(sources).toContain('/api/collections/c-1/cover?v=st.u-4');
		});
	});

	it("draw a site it is filed under on the address that names the site's logo", async () => {
		served.filings = [
			{
				username_id: 'ac-1',
				site_id: 's-1',
				site: 'Northlight Raw',
				username: null,
				person_id: null,
				source: null,
				source_name: null,
				art: 'st',
				cover_asset_id: null,
				cover_upload_id: null,
				cover_at_ms: null,
				icon: 'dev-0123456789abcdef'
			}
		];
		await show();
		await vi.waitFor(() => {
			flushSync();
			const sources = [...host.querySelectorAll('img')].map((one) => one.getAttribute('src'));
			expect(sources).toContain('/api/sites/s-1/cover?v=st.dev-0123456789abcdef');
		});
	});

	it("draw the file's song as a chip that opens the song's page", async () => {
		served.songs = [{ id: 'g-1', name: 'Lantern Hum', cover_asset_id: null, art: 'st' }];
		await show();
		await vi.waitFor(() => {
			flushSync();
			const chip = host.querySelector<HTMLAnchorElement>('a[href="/songs/g-1"]');
			expect(chip?.textContent).toContain('Lantern Hum');
			expect(chip?.querySelector('.monogram .icon')).not.toBeNull();
		});
	});
});

describe('the line under Music', () => {
	function filing(site: string, id: string) {
		return {
			username_id: `ac-${id}`,
			site_id: id,
			site,
			username: null,
			person_id: null,
			source: null,
			source_name: null,
			art: null,
			cover_asset_id: null,
			cover_upload_id: null,
			cover_at_ms: null,
			icon: null
		};
	}

	function musicLine(): string {
		const row = [...pane().querySelectorAll('.fact')].find(
			(one) => one.querySelector('dt')?.textContent?.trim() === 'Music'
		);
		if (!row) throw new Error('there is no Music row');
		return row.querySelector('dd .said')?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
	}

	it('names the one Site the file is filed under as the page that named its song', async () => {
		served.detail = detail({ music: 'A song - A band', music_source: 'site', music_from: null });
		served.filings = [filing('Northlight Raw', 's-1')];

		await show();

		await vi.waitFor(() => {
			flushSync();
			expect(musicLine()).toBe("Named from Northlight Raw's page");
		});
	});

	it('says the download page where the file is under two Sites', async () => {
		served.detail = detail({ music: 'A song - A band', music_source: 'site', music_from: null });
		served.filings = [filing('Northlight Raw', 's-1'), filing('Bramblecast', 's-2')];

		await show();

		await vi.waitFor(() => {
			flushSync();
			expect(musicLine()).toBe('Named from the download page');
		});
	});

	it('draws nothing under a name somebody typed', async () => {
		served.detail = detail({ music: 'A song - A band', music_source: 'typed', music_from: null });

		await show();
		flushSync();

		expect(pane().textContent).toContain('A song - A band');
		expect(musicLine()).toBe('');
	});
});

describe('the fold on a file that is on nothing', () => {
	const NOTHING =
		"This file doesn't have any People, Sites, Collections, Photo Sets, Tags or Songs yet.";

	it('says what is missing when the file is on nothing', async () => {
		await show();
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.entities')?.textContent?.includes(NOTHING)) {
				throw new Error('not said yet');
			}
		});
	});

	it('says nothing of the kind when somebody is on it', async () => {
		served.people = [
			{ id: 'p-1', name: 'Neve Arbogast', cover_asset_id: 'a-9', cover_at_ms: null, art: 'st' }
		];
		await show();
		await vi.waitFor(() => {
			flushSync();
			if (!host.querySelector('.entities')?.textContent?.includes('Neve Arbogast')) {
				throw new Error('no person yet');
			}
		});
		expect(host.querySelector('.entities')?.textContent).not.toContain(NOTHING);
	});
});

function pressEdit(): void {
	const edit = [...host.querySelectorAll<HTMLButtonElement>('.section-heading button')].find(
		(one) => words(one) === 'Edit'
	);
	if (!edit) throw new Error('there is no Edit');
	edit.click();
	flushSync();
}
