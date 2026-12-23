// SPDX-License-Identifier: AGPL-3.0-or-later
/* The wall of faces by hand and by key, the answers over all of a person's files, and what is
   said when the server refuses. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	people: vi.fn(),
	of: vi.fn(),
	answer: vi.fn(),
	decided: vi.fn(),
	openAsset: vi.fn()
}));

vi.mock('$lib/organize/disagreements', async (real) => ({
	...(await real<typeof import('$lib/organize/disagreements')>()),
	disagreeingPeople: mocks.people,
	disagreementsOf: mocks.of,
	answerDisagreements: mocks.answer
}));
vi.mock('$lib/organize/organize.svelte', async (real) => ({
	...(await real<typeof import('$lib/organize/organize.svelte')>()),
	decided: mocks.decided
}));
vi.mock('$lib/library/changes.svelte', async (real) => ({
	...(await real<typeof import('$lib/library/changes.svelte')>()),
	reloadOnLibraryChange: () => {}
}));
vi.mock('$lib/player/asset-view', async (real) => ({
	...(await real<typeof import('$lib/player/asset-view')>()),
	openAsset: mocks.openAsset
}));

import { PRESS_HOLD_MS } from '$lib/components/common/tile-gesture.svelte';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { words } from '$lib/design/testing.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import Panel from './DisagreementsPanel.svelte';

const NAME = 'Esme Wrenfield';

let host: HTMLElement;
let panel: Record<string, unknown> | undefined;
let pager: PagerProps | null = null;

function hers(from: number, count: number, total: number) {
	return {
		items: Array.from({ length: count }, (_, at) => ({
			kind: 'mismatch',
			id: `a${from + at}`,
			size: 1,
			person_id: 'p1',
			source: 'folder',
			faces: [
				{
					track_id: `f${from + at}`,
					asset_id: `a${from + at}`,
					started_ms: 0,
					ended_ms: 0,
					picture_ms: 1500 + at
				}
			]
		})),
		total,
		offset: from
	};
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await Promise.resolve();
	flushSync();
}

async function draw(): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	panel = mount(Panel, {
		target: host,
		props: { onpaging: (next: PagerProps | null) => (pager = next) }
	});
	flushSync();
	await settle();
}

const tiles = () => [...host.querySelectorAll<HTMLElement>('[data-tile-id]')];
const picked = () =>
	tiles()
		.filter((one) => one.getAttribute('aria-pressed') === 'true')
		.map((one) => one.dataset.tileId);

function pickWithCtrl(at: number): void {
	tiles()[at].dispatchEvent(
		new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true })
	);
	flushSync();
}

function key(init: KeyboardEventInit): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
	document.body.dispatchEvent(event);
	flushSync();
	return event;
}

/** One of the answers waiting behind the chevron. */
async function chooseBehindTheChevron(label: string): Promise<void> {
	host.querySelector<HTMLElement>(`[aria-label="More for ${NAME}"]`)!.click();
	await settle();
	const row = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(one) => words(one) === label
	);
	if (!row) throw new Error(`no answer ${label} in ${words(document.body)}`);
	row.click();
	await settle();
}

function dialogButton(label: string): HTMLButtonElement {
	const found = [
		...document.querySelectorAll<HTMLButtonElement>(
			'[role="alertdialog"] button, [role="dialog"] button'
		)
	].find((one) => words(one) === label);
	if (!found) throw new Error(`no ${label} to press`);
	return found;
}

beforeEach(() => {
	mocks.people.mockResolvedValue({
		people: [{ person_id: 'p1', person_name: NAME, count: 3, source: 'folder' }],
		total: 3
	});
	mocks.of.mockResolvedValue(hers(0, 3, 3));
	mocks.answer.mockResolvedValue({ changed: 1, skipped: 0, decision_id: 'receipt' });
	vi.spyOn(toasts, 'show').mockImplementation(() => 0);
});

afterEach(async () => {
	vi.useRealTimers();
	if (panel) await unmount(panel, { outro: false });
	panel = undefined;
	document.body.innerHTML = '';
	for (const mock of Object.values(mocks)) mock.mockReset();
	vi.restoreAllMocks();
});

describe('a load that fails', () => {
	it('says the page could not be loaded, not that nobody disagrees', async () => {
		mocks.people.mockRejectedValue(new Error('down'));
		await draw();
		expect(words(host)).toContain("Sift couldn't load this page. Try again in a moment.");
		expect(words(host)).not.toContain('No disagreements');
	});

	it("says a person's faces could not be loaded, keeping the person on screen", async () => {
		mocks.of.mockRejectedValue(new Error('down'));
		await draw();
		expect(toasts.show).toHaveBeenCalledWith("Those faces couldn't be loaded", { tone: 'error' });
		expect(words(host)).toContain(`Do these faces look like ${NAME}?`);
	});
});

it('steps back to the last page that still holds faces', async () => {
	/* Answered elsewhere while the first page was read: the last page has gone since. */
	const answers: Record<number, ReturnType<typeof hers>> = {
		0: hers(0, 60, 121),
		60: hers(60, 1, 61),
		120: hers(120, 0, 61)
	};
	mocks.of.mockImplementation(async (_: string, { offset }: { offset: number }) => answers[offset]);
	await draw();
	pager!.onlast();
	flushSync();
	await settle();
	expect(mocks.of.mock.calls.map(([, page]) => page.offset)).toEqual([0, 120, 60]);
	expect(pager).toMatchObject({ offset: 60, shown: 1, total: 61 });
	expect(tiles().map((one) => one.dataset.tileId)).toEqual(['a60']);
});

describe('a face on the wall', () => {
	it('opens its file at the moment the face was found', async () => {
		await draw();
		tiles()[1].click();
		expect(mocks.openAsset).toHaveBeenCalledExactlyOnceWith('a1', [], 1501);
	});

	it('is picked by a held press, which does not open it', async () => {
		vi.useFakeTimers();
		await draw();
		tiles()[2].dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		vi.advanceTimersByTime(PRESS_HOLD_MS);
		tiles()[2].dispatchEvent(new PointerEvent('pointerup', { bubbles: true, button: 0 }));
		tiles()[2].click();
		flushSync();
		expect(picked()).toEqual(['a2']);
		expect(mocks.openAsset).not.toHaveBeenCalled();
	});

	for (const ending of ['pointerup', 'pointercancel']) {
		it(`is not picked by a press that ends early with ${ending}`, async () => {
			vi.useFakeTimers();
			await draw();
			tiles()[2].dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
			vi.advanceTimersByTime(PRESS_HOLD_MS - 1);
			tiles()[2].dispatchEvent(new PointerEvent(ending, { bubbles: true, button: 0 }));
			vi.advanceTimersByTime(PRESS_HOLD_MS);
			flushSync();
			expect(picked()).toEqual([]);
		});
	}

	it('is confirmed on its own by its Yes', async () => {
		await draw();
		const yes = host.querySelectorAll<HTMLElement>(
			`.pair [aria-label="Yes, this face is ${NAME}"]`
		);
		yes[1].click();
		await settle();
		expect(mocks.answer).toHaveBeenCalledExactlyOnceWith('p1', true, 'picked', ['a1']);
		expect(mocks.decided).toHaveBeenCalledWith(
			'One face is confirmed',
			'receipt',
			expect.anything()
		);
	});
});

describe('the keys over the wall', () => {
	it('take back the last pick, make it again, and keep the press from the screen', async () => {
		await draw();
		pickWithCtrl(0);
		pickWithCtrl(2);
		expect(picked()).toEqual(['a0', 'a2']);
		expect(key({ key: 'z', ctrlKey: true }).defaultPrevented).toBe(true);
		expect(picked()).toEqual(['a0']);
		key({ key: 'Z', ctrlKey: true, shiftKey: true });
		expect(picked()).toEqual(['a0', 'a2']);
		expect(mocks.answer).not.toHaveBeenCalled();
	});

	it('let go of every pick on Escape, which reaches the screen only with none picked', async () => {
		const beyond = vi.fn();
		await draw();
		pickWithCtrl(0);
		const stop = vi.spyOn(KeyboardEvent.prototype, 'stopPropagation').mockImplementation(beyond);
		key({ key: 'Escape' });
		expect(picked()).toEqual([]);
		expect(beyond).toHaveBeenCalledTimes(1);
		key({ key: 'Escape' });
		expect(beyond).toHaveBeenCalledTimes(1);
		stop.mockRestore();
	});
});

describe('the answers behind the chevron', () => {
	it('say no to the page as the files on it', async () => {
		mocks.answer.mockResolvedValue({ changed: 3, skipped: 0, decision_id: null });
		await draw();
		await chooseBehindTheChevron(`No, these 3 aren't ${NAME}`);
		expect(mocks.answer).toHaveBeenCalledExactlyOnceWith('p1', false, 'page', ['a0', 'a1', 'a2']);
		expect(mocks.decided).toHaveBeenCalledWith(
			`${NAME} is no longer on 3 files`,
			null,
			expect.anything()
		);
	});

	const ALL = [
		{
			yes: true,
			row: `Yes, all 1,240 are ${NAME}`,
			asks: `Confirm all 1,240 faces as ${NAME}?`,
			act: 'Confirm all',
			says: '1,240 faces are confirmed'
		},
		{
			yes: false,
			row: `No, none of the 1,240 are ${NAME}`,
			asks: `Clear ${NAME} from all 1,240 files?`,
			act: `Clear ${NAME}`,
			says: `${NAME} is no longer on 1,240 files`
		}
	];

	for (const one of ALL) {
		it(`ask first, then answer ${one.yes ? 'yes' : 'no'} for every file of theirs`, async () => {
			mocks.of.mockResolvedValue(hers(0, 3, 1240));
			mocks.answer.mockResolvedValue({ changed: 1240, skipped: 0, decision_id: 'receipt' });
			await draw();
			await chooseBehindTheChevron(one.row);
			expect(words(document.body)).toContain(one.asks);
			expect(mocks.answer).not.toHaveBeenCalled();
			dialogButton(one.act).click();
			await settle();
			expect(mocks.answer).toHaveBeenCalledExactlyOnceWith('p1', one.yes, 'all', []);
			expect(mocks.decided).toHaveBeenCalledWith(one.says, 'receipt', expect.anything());
		});
	}

	it('answer nothing when the question is cancelled', async () => {
		await draw();
		await chooseBehindTheChevron(`No, none of the 3 are ${NAME}`);
		dialogButton('Cancel').click();
		await settle();
		expect(mocks.answer).not.toHaveBeenCalled();
	});
});

for (const [said, label] of [
	["Those faces couldn't be confirmed", `Yes, this face is ${NAME}`],
	["Those files couldn't be changed", `No, this face isn't ${NAME}`]
]) {
	it(`says "${said}" when the answer is refused, and can be pressed again`, async () => {
		mocks.answer.mockRejectedValue(new Error('down'));
		await draw();
		const button = host.querySelector<HTMLButtonElement>(`.pair [aria-label="${label}"]`)!;
		button.click();
		await settle();
		expect(toasts.show).toHaveBeenCalledWith(said, { tone: 'error' });
		expect(mocks.decided).not.toHaveBeenCalled();
		button.click();
		await settle();
		expect(mocks.answer).toHaveBeenCalledTimes(2);
	});
}
