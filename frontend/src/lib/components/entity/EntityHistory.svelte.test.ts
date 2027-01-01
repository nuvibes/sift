import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import type { Snippet } from 'svelte';

import { reactiveProps, words } from '$lib/design/testing.svelte';
import type { HistoryEvent } from '$lib/components/common/history';

const asked = vi.hoisted(() => ({
	history: vi.fn(),
	site: vi.fn(),
	tag: vi.fn(),
	collection: vi.fn(),
	photoSet: vi.fn(),
	song: vi.fn(),
	undo: vi.fn(),
	words: vi.fn()
}));

vi.mock('$lib/api/history', () => {
	const paged =
		(whole: (id: string) => Promise<unknown[]>) =>
		async (id: string, ask: { offset?: number; limit?: number; q?: string } = {}) => {
			if (ask.q) asked.words(ask.q);
			const lines = await whole(id);
			const end = Math.max(0, lines.length - (ask.offset ?? 0));
			return {
				items: lines.slice(Math.max(0, end - (ask.limit ?? 50)), end),
				total: lines.length,
				offset: ask.offset ?? 0
			};
		};
	return {
		historyOfPerson: paged(asked.history),
		historyOfSite: paged(asked.site),
		historyOfTag: paged(asked.tag),
		historyOfCollection: paged(asked.collection),
		historyOfPhotoSet: paged(asked.photoSet),
		historyOfSong: paged(asked.song),
		undoAt: asked.undo
	};
});

import { answered } from '$lib/organize/organize.svelte';
import { libraryChanges, recorded } from '$lib/library/changes.svelte';
import { ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import EntityHistory from './EntityHistory.svelte';

function event(overrides: Partial<HistoryEvent> = {}): HistoryEvent {
	return {
		at: 1757000000,
		actor: 'sift',
		actor_name: 'Sift',
		kind: 'added',
		what: 'Added to the library.',
		undo: null,
		reversed: false,
		pieces: [],
		means: '',
		detail: [],
		via: null,
		how: null,
		receipt: null,
		since: null,
		away: null,
		more: '',
		more_pieces: [],
		press: null,
		files: null,
		...overrides
	};
}

let host: HTMLElement;
let instance: Record<string, unknown> | null = null;

beforeEach(() => {
	asked.history.mockResolvedValue([]);
	for (const one of [asked.site, asked.tag, asked.collection, asked.photoSet]) {
		one.mockResolvedValue([]);
	}
	asked.undo.mockResolvedValue('Undone: Settled at the workbench');
});

afterEach(() => {
	takeItAway();
	vi.clearAllMocks();
});

function takeItAway() {
	if (instance) void unmount(instance, { outro: false });
	instance = null;
	host?.remove();
}

type Subject = 'person' | 'site' | 'tag' | 'collection' | 'photo_set';

function draw(props: {
	subject: Subject;
	id: string;
	name?: string;
	waiting?: Snippet;
	identity?: Snippet;
}) {
	host = document.createElement('div');
	document.body.append(host);
	instance = mount(EntityHistory, { target: host, props });
	flushSync();
	return host;
}

async function settle() {
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

function rows(): HTMLElement[] {
	return [...host.querySelectorAll('.history-row')] as HTMLElement[];
}

const reading = () => host.querySelector('.loading[aria-busy=true]')?.getAttribute('aria-label');

describe('a thread longer than a page', () => {
	const thread = (lines: number) =>
		Array.from({ length: lines }, (_, at) => event({ at: at + 1, what: `line ${at + 1}` }));
	const press = (label: string) =>
		[...host.querySelectorAll('button')].find(
			(one) => one.getAttribute('aria-label') === label || words(one) === label
		);

	it('opens on its newest page, newest first, and says how many lines there are in all', async () => {
		asked.history.mockResolvedValue(thread(120));

		draw({ subject: 'person', id: 'p1' });
		await settle();

		expect(rows()).toHaveLength(50);
		expect(words(rows()[0])).toContain('line 120');
		expect(words(rows()[49])).toContain('line 71');
		expect(words(host)).toContain('of 120 lines');
	});

	it('turns to the older lines with the pager', async () => {
		asked.history.mockResolvedValue(thread(120));
		draw({ subject: 'person', id: 'p1' });
		await settle();

		press('Next page')!.click();
		await settle();

		expect(words(rows()[0])).toContain('line 70');
		expect(words(rows()[49])).toContain('line 21');

		press('Go to the last page')!.click();
		await settle();

		expect(rows()).toHaveLength(20);
		expect(words(rows()[19])).toContain('line 1');
	});

	it('turns back to the newer lines, to a page by its number, and to the first', async () => {
		asked.history.mockResolvedValue(thread(120));
		draw({ subject: 'person', id: 'p1' });
		await settle();

		press('Go to the last page')!.click();
		await settle();
		press('Previous page')!.click();
		await settle();
		expect(words(rows()[0])).toContain('line 70');

		press('Show page 3')!.click();
		await settle();
		expect(words(rows()[19])).toContain('line 1');

		press('Go to the first page')!.click();
		await settle();
		expect(words(rows()[0])).toContain('line 120');
	});

	it('has no pager where the whole thread is on its first page', async () => {
		asked.history.mockResolvedValue(thread(30));

		draw({ subject: 'person', id: 'p1' });
		await settle();

		expect(rows()).toHaveLength(30);
		expect(press('Next page')).toBeUndefined();
	});
});

describe('a search', () => {
	it('is asked of the server, from the first page, and an empty answer says the words', async () => {
		asked.history.mockResolvedValue([event({ what: 'Added to the library.' })]);
		draw({ subject: 'person', id: 'p1', name: 'Wren Halloway' });
		await settle();
		const box = host.querySelector('input')!;

		asked.history.mockResolvedValue([]);
		box.value = 'reed 6';
		box.dispatchEvent(new Event('input', { bubbles: true }));
		box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await vi.waitFor(() => expect(asked.words).toHaveBeenLastCalledWith('reed 6'));
		await settle();

		expect(words(host.querySelector('.empty'))).toBe('No matches for "reed 6".');
	});
});

describe('asking', () => {
	it('asks the person address once, when it is first shown', async () => {
		draw({ subject: 'person', id: 'p1' });
		await settle();
		await settle();

		expect(asked.history).toHaveBeenCalledTimes(1);
		expect(asked.history).toHaveBeenCalledWith('p1');
	});

	it('says who it is reading about while the answer is on its way', () => {
		asked.history.mockReturnValue(new Promise(() => {}));

		draw({ subject: 'person', id: 'p1', name: 'Marisol Vance' });

		expect(reading()).toBe('Loading history for Marisol Vance');
	});

	it('still says something true when the screen has no name for them yet', () => {
		asked.history.mockReturnValue(new Promise(() => {}));

		draw({ subject: 'person', id: 'p1' });

		expect(reading()).toBe('Loading history');
	});
});

describe('whose history it is', () => {
	it('draws what the page hands it above the heading, so the thing stays named on this tab', async () => {
		asked.history.mockResolvedValue([event()]);
		const identity = createRawSnippet(() => ({
			render: () => '<p data-identity>Elina Sorrel</p>'
		}));

		draw({ subject: 'person', id: 'p1', identity });
		await settle();

		const named = host.querySelector('[data-identity]');
		expect(named?.closest('.above')).not.toBeNull();
		expect(named?.closest('.thread')).toBeNull();
	});

	it('draws nothing above the heading where the page hands it nothing', async () => {
		asked.history.mockResolvedValue([event()]);

		draw({ subject: 'person', id: 'p1' });
		await settle();

		expect(host.querySelector('.above')).toBeNull();
	});
});

describe('what is waiting on the record', () => {
	function question() {
		return createRawSnippet(() => ({
			render: () => '<p data-waiting>One field a stash-box disagrees with</p>'
		}));
	}

	it('draws it in a column of its own, beside the thread rather than inside it', async () => {
		asked.history.mockResolvedValue([event()]);

		draw({ subject: 'person', id: 'p1', waiting: question() });
		await settle();

		const waiting = host.querySelector('[data-waiting]');
		const thread = host.querySelector('.history-row');
		if (!waiting || !thread) throw new Error('the pane drew neither the question nor the thread');
		expect(waiting.closest('.thread')).toBeNull();
		expect(thread.closest('.beside')).toBeNull();
		expect(waiting.closest('.beside')).not.toBeNull();
		expect(thread.closest('.thread')).not.toBeNull();
	});

	it('draws it even when the thread itself could not be read', async () => {
		asked.history.mockRejectedValue(new Error('no'));

		draw({ subject: 'person', id: 'p1', waiting: question() });
		await settle();
		await settle();

		expect(host.querySelector('.problem')).not.toBeNull();
		expect(host.querySelector('[data-waiting]')).not.toBeNull();
	});
});

describe('what it draws', () => {
	it('hands the events to the shared list newest first, as a paged list reads', async () => {
		asked.history.mockResolvedValue([
			event({ what: 'Added to the library.' }),
			event({ what: 'Agreed that is them.', kind: 'confirmed', at: 1757000100 })
		]);

		draw({ subject: 'person', id: 'p1' });
		await settle();

		expect(rows().map((row) => words(row.querySelector('.what')))).toEqual([
			'Agreed that is them.',
			'Added to the library.'
		]);
	});

	it('says nothing is recorded about the person by name', async () => {
		draw({ subject: 'person', id: 'p1', name: 'Wren Halloway' });
		await settle();

		expect(words(host.querySelector('.empty'))).toBe('No history for Wren Halloway yet.');
	});

	it("draws the page's own thing as its name with no link, and every other thing as one", async () => {
		const piece = (text: string, kind: string | null = null, id: string | null = null) => ({
			text,
			kind,
			id,
			href: null,
			gone: false,
			rest: [],
			lead: ''
		});
		asked.history.mockResolvedValue([
			event({
				pieces: [
					piece('Sift recognized '),
					piece('Wren Halloway', 'person', 'p1'),
					piece(' in '),
					piece('clip.mp4', 'asset', 'a1'),
					piece(' beside '),
					piece('Ada Lumen', 'person', 'p2')
				]
			})
		]);

		draw({ subject: 'person', id: 'p1', name: 'Wren Halloway' });
		await settle();

		expect(words(host.querySelector('.what'))).toBe(
			'Sift recognized Wren Halloway in clip.mp4 beside Ada Lumen'
		);
		const linked = [...host.querySelectorAll('.what a')].map((one) => words(one));
		expect(linked).toEqual(['clip.mp4', 'Ada Lumen']);
	});
});

describe('when the read fails', () => {
	it('says so, rather than leaving the busy line spinning for ever', async () => {
		asked.history.mockRejectedValue(new Error('offline'));

		draw({ subject: 'person', id: 'p1' });
		await settle();

		expect(words(host.querySelector('.problem'))).toBe("Sift couldn't load that history.");
	});

	it('asks again the next time it is shown, because a failure is not an answer', async () => {
		asked.history.mockRejectedValueOnce(new Error('offline'));

		draw({ subject: 'person', id: 'p1' });
		await settle();
		expect(host.querySelector('.problem')).not.toBeNull();

		takeItAway();
		asked.history.mockResolvedValue([event({ what: 'Added to the library.' })]);

		draw({ subject: 'person', id: 'p1' });
		await settle();

		expect(asked.history).toHaveBeenCalledTimes(2);
		expect(rows()).toHaveLength(1);
		expect(host.querySelector('.problem')).toBeNull();
	});
});

describe('moving between two of them', () => {
	type Answer = { give: (events: HistoryEvent[]) => void; refuse: (why: Error) => void };

	function drawMoving(): { props: { subject: 'person'; id: string }; answers: Answer[] } {
		const answers: Answer[] = [];
		asked.history.mockImplementation(
			() => new Promise((give, refuse) => answers.push({ give, refuse }))
		);

		const props = reactiveProps({ subject: 'person' as const, id: 'p1' });
		host = document.createElement('div');
		document.body.append(host);
		instance = mount(EntityHistory, { target: host, props });
		flushSync();
		return { props, answers };
	}

	it('takes the last one off the screen before the next one is read', async () => {
		const { props, answers } = drawMoving();
		answers[0].give([event({ what: 'Added to the library.' })]);
		await settle();
		expect(rows()).toHaveLength(1);

		props.id = 'p2';
		flushSync();

		expect(rows()).toHaveLength(0);
		expect(asked.history).toHaveBeenCalledTimes(2);
	});

	it('does not draw a slower answer for the one moved away from', async () => {
		const { props, answers } = drawMoving();
		props.id = 'p2';
		flushSync();

		answers[0].give([event({ what: 'Added to the library.' })]);
		await settle();
		expect(rows()).toHaveLength(0);

		answers[1].give([event({ what: 'Agreed that is them.', kind: 'confirmed' })]);
		await settle();
		expect(rows().map((row) => words(row.querySelector('.what')))).toEqual([
			'Agreed that is them.'
		]);
	});

	it('does not report a failure for the one moved away from', async () => {
		const { props, answers } = drawMoving();
		props.id = 'p2';
		flushSync();

		answers[0].refuse(new Error('offline'));
		await settle();

		expect(host.querySelector('.problem')).toBeNull();
		expect(reading()).toBe('Loading history');
	});
});

describe('taking one back', () => {
	const reversible = event({
		kind: 'decided',
		what: 'Settled at the workbench.',
		undo: { kind: 'decision', id: 'd7' }
	});

	async function drawOneUndoable() {
		asked.history.mockResolvedValue([reversible]);
		draw({ subject: 'person', id: 'p1' });
		await settle();
		return host.querySelector('.history-row button') as HTMLButtonElement;
	}

	it('hands the whole event to the module that knows which door it opens', async () => {
		const undo = await drawOneUndoable();

		undo.click();
		await settle();

		expect(asked.undo).toHaveBeenCalledTimes(1);
		expect(asked.undo).toHaveBeenCalledWith(reversible.undo, reversible);
	});

	it('re-reads afterwards, so the thread says what it is now rather than what it was', async () => {
		const undo = await drawOneUndoable();
		asked.history.mockResolvedValue([
			{ ...reversible, reversed: true },
			event({ kind: 'undone', what: 'Taken back.', at: 1757000200 })
		]);

		undo.click();
		await settle();

		expect(asked.history).toHaveBeenCalledTimes(2);
		expect(rows()).toHaveLength(2);
		expect(toasts.items.map((one) => one.message)).toContain('Undone: Settled at the workbench');
	});

	it("says the server's sentence for a refusal, and what part of it could not come back", async () => {
		const shown = vi.spyOn(toasts, 'show');
		const undo = await drawOneUndoable();
		asked.undo.mockRejectedValueOnce(
			new ApiError(
				409,
				'You already have a tag called "poolside"',
				undefined,
				undefined,
				false,
				true
			)
		);
		undo.click();
		await settle();
		expect(shown).toHaveBeenLastCalledWith('You already have a tag called "poolside"', {
			tone: 'error',
			failure: expect.anything()
		});

		asked.undo.mockRejectedValueOnce(new ApiError(500, 'Something went wrong'));
		(host.querySelector('.history-row button') as HTMLButtonElement).click();
		await settle();
		expect(shown).toHaveBeenLastCalledWith("Sift couldn't undo that change", {
			tone: 'error',
			failure: expect.anything()
		});

		asked.undo.mockResolvedValueOnce('Put 2 of the 3 files back.');
		(host.querySelector('.history-row button') as HTMLButtonElement).click();
		await settle();
		expect(shown).toHaveBeenCalledWith('Put 2 of the 3 files back.');
	});
});

describe('the subject', () => {
	it('decides which address is asked, from the table and not from a branch', () => {
		const cases = [
			['site', asked.site],
			['tag', asked.tag],
			['collection', asked.collection],
			['photo_set', asked.photoSet]
		] as const;

		for (const [subject, reader] of cases) {
			draw({ subject, id: 'x1' });
			expect(reader).toHaveBeenCalledWith('x1');
			takeItAway();
		}

		expect(asked.history).not.toHaveBeenCalled();
	});

	it('says what is empty by the name of the page it is on', async () => {
		asked.site.mockResolvedValue([]);

		const where = draw({ subject: 'site', id: 'pf1', name: 'Studio' });
		await settle();

		expect(words(where.querySelector('.empty'))).toBe('No history for Studio yet.');
	});
});

describe('a decision made beside it', () => {
	it('reads the thread again when something is decided, keeping the old one up meanwhile', async () => {
		asked.history.mockResolvedValue([event({ what: 'Added to the library.' })]);
		draw({ subject: 'person', id: 'p1' });
		await settle();
		expect(asked.history).toHaveBeenCalledTimes(1);

		let land: (events: HistoryEvent[]) => void = () => {};
		asked.history.mockReturnValue(new Promise((yes) => (land = yes)));
		answered.changed();
		await vi.waitFor(() => expect(asked.history).toHaveBeenCalledTimes(2));
		expect(host.querySelector('.empty')).toBeNull();
		expect(rows()).toHaveLength(1);

		land([event({ what: 'Kept your answer for Jane' }), event()]);
		await settle();

		expect(rows()).toHaveLength(2);
		expect(words(rows()[1])).toContain('Kept your answer for Jane');
	});

	it('reads the thread again when this tab writes anything it records', async () => {
		draw({ subject: 'collection', id: 'c1' });
		await settle();
		expect(asked.collection).toHaveBeenCalledTimes(1);

		recorded.changed();
		await vi.waitFor(() => expect(asked.collection).toHaveBeenCalledTimes(2));
	});

	it('reads the thread again when the server says the library moved', async () => {
		draw({ subject: 'collection', id: 'c1' });
		await settle();

		libraryChanges.changed();
		await vi.waitFor(() => expect(asked.collection).toHaveBeenCalledTimes(2));
	});

	it('asks once for a burst of bells, not once per bell', async () => {
		draw({ subject: 'tag', id: 't1' });
		await settle();

		answered.changed();
		recorded.changed();
		libraryChanges.changed();
		await vi.waitFor(() => expect(asked.tag).toHaveBeenCalledTimes(2));
		await new Promise((done) => setTimeout(done, 400));
		expect(asked.tag).toHaveBeenCalledTimes(2);
	});

	it('does not read twice on opening, whatever the signal already says', async () => {
		answered.changed();
		recorded.changed();
		libraryChanges.changed();
		draw({ subject: 'person', id: 'p1' });
		await settle();
		await new Promise((done) => setTimeout(done, 400));
		await settle();

		expect(asked.history).toHaveBeenCalledTimes(1);
	});
});
