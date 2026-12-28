/* App History pressed: narrowing it, turning its pages, a run's report, and what a refused undo
 * says. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import type { LedgerEvent, LedgerPage } from '$lib/library/ledger';
import { PAGE } from '$lib/library/ledger';
import { pressWithMouse } from '../../test-setup';
import Ledger from './Ledger.svelte';
import { COPY } from './Ledger.search';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';

const mocks = vi.hoisted(() => ({
	readLedger: vi.fn(),
	undoAll: vi.fn(),
	undoAt: vi.fn(),
	pressFiles: vi.fn(),
	get: vi.fn(),
	copyText: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/library/ledger', async (original) => ({
	...(await original<typeof import('$lib/library/ledger')>()),
	readLedger: mocks.readLedger,
	undoAll: mocks.undoAll
}));
vi.mock('$lib/api/history', async (original) => ({
	...(await original<typeof import('$lib/api/history')>()),
	undoAt: mocks.undoAt,
	pressFiles: mocks.pressFiles
}));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));
vi.mock('$lib/shell/clipboard', async (original) => ({
	...(await original<typeof import('$lib/shell/clipboard')>()),
	copyText: mocks.copyText
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

/** One run of plain words, as the server sends it. */
const words = (text: string) => ({
	text,
	kind: null,
	id: null,
	href: null,
	gone: false,
	rest: [],
	lead: ''
});

function event(id: string, over: Partial<LedgerEvent> = {}): LedgerEvent {
	return {
		id,
		at: 1_760_000_000,
		actor: { kind: 'sift', id: null, name: null },
		verb: 'added',
		subjects: [],
		object: null,
		count: null,
		receipt: null,
		pieces: [words(`Sift added ${id}`)],
		detail: [],
		more: '',
		more_pieces: [],
		folded: 1,
		first: id,
		standing: 0,
		files: null,
		report: null,
		still: null,
		...over
	};
}

const RECEIPT: NonNullable<LedgerEvent['receipt']> = {
	queue: 'folder-claims',
	title: 'Named 12 files from a folder',
	detail: '',
	reversed_at: null,
	final: false,
	taken_back: null
};

const page = (items: LedgerEvent[], total = items.length, offset = 0): LedgerPage => ({
	items,
	total,
	offset
});

/** Answer every read from a record of this many lines, the page asked for each time. */
function recordOf(count: number) {
	const all = Array.from({ length: count }, (_, at) => event(`line-${at}`));
	mocks.readLedger.mockImplementation(async ({ offset }: { offset: number }) =>
		page(all.slice(offset, offset + PAGE), count, offset)
	);
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

async function draw() {
	drawn = mount(Ledger, { target: host });
	await settle();
}

const lines = () => [...host.querySelectorAll('.what .line')].map((one) => one.textContent?.trim());
/** What the pane says went wrong, over the list. */
const notes = () =>
	[...host.querySelectorAll('.note')].map((one) => one.textContent?.trim()).join(' ');
const labelOf = (one: Element) => (one.querySelector('.label') ?? one).textContent?.trim();

function button(named: string): HTMLButtonElement | undefined {
	return [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => labelOf(one) === named || one.getAttribute('aria-label') === named
	);
}

async function press(named: string) {
	const found = button(named);
	if (!found) throw new Error(`no button ${named} in: ${document.body.textContent}`);
	found.click();
	await settle();
}

/** Choose one answer of a filter over the list, by the filter's place on the line. */
async function narrow(filter: number, to: string) {
	pressWithMouse(host.querySelectorAll('.filters .ui-select')[filter]);
	await settle();
	const answer = [...document.querySelectorAll('.ui-select-item')].find(
		(one) => one.textContent?.trim() === to
	);
	if (!answer) throw new Error(`no answer ${to}`);
	pressWithMouse(answer);
	await settle();
}

beforeEach(() => {
	vi.useFakeTimers();
	mocks.readLedger.mockResolvedValue(page([]));
	host = document.createElement('div');
	document.body.append(host);
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.clearAllTimers();
	vi.useRealTimers();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('the filters over the list', () => {
	it.each([
		[0, 'People', { kind: 'person' }],
		[1, 'Renamed', { verb: 'renamed' }],
		[2, COPY.show.decisions, { decisions: true }]
	])('filter %i reads the first page again for %s', async (filter, answer, asked) => {
		mocks.readLedger.mockResolvedValue(page([event('one')]));
		await draw();
		mocks.readLedger.mockClear();

		await narrow(filter, answer);

		expect(mocks.readLedger).toHaveBeenCalledExactlyOnceWith({
			kind: undefined,
			verb: undefined,
			decisions: undefined,
			limit: PAGE,
			offset: 0,
			...asked
		});
	});

	it('says nothing matches a filter, rather than that nothing has happened', async () => {
		await draw();
		expect(host.textContent).toContain(COPY.empty);

		await narrow(0, 'People');

		expect(host.textContent).toContain(COPY.noMatchTitle);
		expect(host.textContent).toContain(COPY.noMatch);
		expect(host.textContent).not.toContain(COPY.empty);
	});
});

describe('the pages of the list', () => {
	/* Where the list was left outlives the pane, so each ends on the first page again. */
	it('goes to the last page and back one', async () => {
		recordOf(120);
		await draw();

		await press('Go to the last page');
		expect(lines()).toHaveLength(20);
		expect(lines()[0]).toBe('Sift added line-100');

		await press('Previous page');
		expect(lines()[0]).toBe('Sift added line-50');

		await press('Previous page');
		expect(lines()[0]).toBe('Sift added line-0');
	});

	it('keeps the page on screen and says so when the next could not be read', async () => {
		recordOf(120);
		await draw();
		mocks.readLedger.mockRejectedValue(new Error('down'));

		await press('Next page');

		expect(notes()).toContain(COPY.cannotLoadMore);
		expect(lines()[0]).toBe('Sift added line-0');
	});
});

describe('undoing from the list', () => {
	it('says a decision was not undone, and still offers it', async () => {
		mocks.readLedger.mockResolvedValue(page([event('one', { receipt: RECEIPT })]));
		mocks.undoAt.mockRejectedValue(new Error('down'));
		await draw();

		await press(COPY.undo);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.notUndone, {
			tone: 'error',
			failure: expect.anything()
		});
		expect(button(COPY.undo)?.disabled).toBe(false);
	});

	it('says a press of many was not undone, and still offers it', async () => {
		mocks.readLedger.mockResolvedValue(
			page([event('many', { folded: 3, standing: 3, receipt: RECEIPT })])
		);
		mocks.undoAll.mockRejectedValue(new Error('down'));
		await draw();

		await press(COPY.undoAll);
		document.querySelector<HTMLButtonElement>('[role="alertdialog"] .confirm')?.click();
		await settle();

		expect(mocks.undoAll).toHaveBeenCalledOnce();
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(COPY.notUndone, {
			tone: 'error',
			failure: expect.anything()
		});
		expect(button(COPY.undoAll)?.disabled).toBe(false);
	});
});

describe("a run's report", () => {
	const REPORT = 'Read 12 files in 3 seconds';

	beforeEach(() => {
		mocks.readLedger.mockResolvedValue(page([event('run', { verb: 'ran', report: 'run/1' })]));
		mocks.get.mockResolvedValue({ text: REPORT, hidden_left_out: false });
	});

	it('says beside it, and not in the copy, that Hidden is left out of it', async () => {
		mocks.copyText.mockResolvedValue(true);
		await draw();
		await press(COPY.showReport);
		expect(host.textContent).not.toContain(COPY.hiddenLeftOut);
		await press(COPY.hideReport);

		mocks.get.mockResolvedValue({ text: 'Read some files', hidden_left_out: true });
		await press(COPY.showReport);
		expect(host.querySelector('.left-out p')?.textContent).toBe(COPY.hiddenLeftOut);
		// Settings covers the top bar, so the press that unlocks Hidden stands beside the sentence.
		vaultPrompt.asking = false;
		host.querySelector<HTMLButtonElement>('.left-out button')?.click();
		expect(vaultPrompt.asking).toBe(true);
		vaultPrompt.asking = false;
		await press(COPY.copyReport);
		expect(mocks.copyText).toHaveBeenCalledExactlyOnceWith('Read some files');
	});

	it('is off the screen as Hidden shuts, and comes back as it reads now', async () => {
		await draw();
		await press(COPY.showReport);

		let answer = (_report: unknown) => {};
		mocks.get.mockReturnValue(new Promise((resolve) => (answer = resolve)));
		vault.generation += 1;
		await settle();
		expect(host.textContent).not.toContain(REPORT);

		answer({ text: 'Read some files', hidden_left_out: true });
		await settle();
		expect(host.querySelector('.report')?.textContent).toBe('Read some files');
	});

	it('is asked for again where Hidden shut before it was answered', async () => {
		let answer = (_report: unknown) => {};
		mocks.get.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
		mocks.get.mockResolvedValue({ text: 'Read some files', hidden_left_out: true });
		await draw();
		await press(COPY.showReport);
		vault.generation += 1;
		await settle();

		answer({ text: REPORT, hidden_left_out: false });
		await settle();
		expect(mocks.get).toHaveBeenCalledTimes(2);
		expect(host.querySelector('.report')?.textContent).toBe('Read some files');
	});

	it('opens under its line, and shuts again without a second read', async () => {
		await draw();

		await press(COPY.showReport);
		expect(mocks.get).toHaveBeenCalledExactlyOnceWith('/performance/runs/run%2F1/report');
		expect(host.querySelector('.report')?.textContent).toBe(REPORT);

		await press(COPY.hideReport);
		expect(host.querySelector('.report')).toBeNull();
		expect(button(COPY.copyReport)).toBeUndefined();
		expect(mocks.get).toHaveBeenCalledOnce();
	});

	it('says when it could not be loaded, until it is asked for again', async () => {
		mocks.get.mockRejectedValueOnce(new Error('down'));
		await draw();

		await press(COPY.showReport);
		expect(notes()).toContain(COPY.cannotReport);
		expect(host.querySelector('.report')).toBeNull();

		await press(COPY.showReport);
		expect(notes()).not.toContain(COPY.cannotReport);
		expect(host.querySelector('.report')?.textContent).toBe(REPORT);
	});

	it('is copied whole, and the press says Copied for two seconds', async () => {
		mocks.copyText.mockResolvedValue(true);
		await draw();
		await press(COPY.showReport);

		await press(COPY.copyReport);
		expect(mocks.copyText).toHaveBeenCalledExactlyOnceWith(REPORT);
		expect(button(COPY.copied)).toBeDefined();

		await vi.advanceTimersByTimeAsync(2_000);
		flushSync();
		expect(button(COPY.copied)).toBeUndefined();
		expect(button(COPY.copyReport)).toBeDefined();
	});

	it('says to copy it by hand where the browser blocks copying', async () => {
		mocks.copyText.mockResolvedValue(false);
		await draw();
		await press(COPY.showReport);

		await press(COPY.copyReport);

		expect(notes()).toContain(COPY.blocked);
		expect(button(COPY.copied)).toBeUndefined();
	});
});

describe('what a line opens to', () => {
	const file = (at: number) => ({
		kind: 'asset',
		id: `f${at}`,
		name: `quillmoss-${at}.jpg`,
		href: `/asset/f${at}`,
		gone: false
	});

	it("reads a press's further files from where its list has got to", async () => {
		const first = Array.from({ length: 5 }, (_, at) => file(at));
		mocks.readLedger.mockResolvedValue(
			page([
				event('press', {
					files: 7,
					detail: [{ kind: 'asset', words: '7 files', entries: first }] as LedgerEvent['detail']
				})
			])
		);
		mocks.pressFiles.mockResolvedValue({
			items: [5, 6].map((at) => file(at))
		});
		await draw();
		const listed = () => host.querySelectorAll('.each li').length;
		expect(listed()).toBe(5);

		await press('Show 2 more');

		expect(mocks.pressFiles).toHaveBeenCalledExactlyOnceWith('press', 5);
		expect(listed()).toBe(7);
	});

	it('links what else a decision wrote, where the server names it', async () => {
		const named = { ...words('Rooftop'), kind: 'tag', id: 't1', href: '/tags/t1' };
		mocks.readLedger.mockResolvedValue(
			page([event('one', { receipt: RECEIPT, more_pieces: [words('Also added '), named] })])
		);
		await draw();

		const since = host.querySelector('.since');
		expect(since?.textContent?.replace(/\s+/g, ' ').trim()).toBe('Also added Rooftop');
		expect(since?.querySelector('a')?.textContent?.trim()).toBe('Rooftop');
	});
});
