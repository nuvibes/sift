/* A swap's receipt, drawn: the heavy number and its context, a row per group with how it was
 * filed, what was not taken and why, the folder, and the Undo that asks once and then says what it
 * removed. On the host the same card says what was sent. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import SwapReceipt from './SwapReceipt.svelte';
import SwapReceiptCard from './SwapReceiptCard.svelte';
import { ApiError } from '$lib/api/client';
import type { ReceiptListed, ReceiptThing, SwapReceipt as Receipt } from './receipt';
import { GUEST_RECEIPT, UNDO } from './samples';
import { jobChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

const api = vi.hoisted(() => ({
	readReceipt: vi.fn(),
	readListed: vi.fn(),
	undoSwap: vi.fn(),
	goto: vi.fn()
}));

vi.mock('./receipt', async (real) => ({
	...(await real<typeof import('./receipt')>()),
	readReceipt: (id: string) => api.readReceipt(id),
	readListed: (...asked: unknown[]) => api.readListed(...asked),
	undoSwap: (id: string) => api.undoSwap(id)
}));

vi.mock('$app/navigation', () => ({ goto: (to: string) => api.goto(to) }));

function guestReceipt(over: Partial<Receipt> = {}): Receipt {
	return { ...GUEST_RECEIPT, ...over };
}

let host: HTMLElement;
let shown: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (shown) unmount(shown);
	shown = undefined;
	host?.remove();
	document.body.innerHTML = '';
	vi.clearAllMocks();
	vi.useRealTimers();
});

function draw<P extends Record<string, unknown>>(component: unknown, props: P): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(component as never, { target: host, props });
	flushSync();
	return host;
}

function said(where: Element): string {
	return (where.textContent ?? '').replace(/\s+/g, ' ').trim();
}

function button(where: ParentNode, words: string): HTMLButtonElement {
	const found = [...where.querySelectorAll('button')].find(
		(one) => said(one.querySelector('.label') ?? one) === words
	);
	if (!found) throw new Error(`no "${words}" button`);
	return found;
}

async function settle(): Promise<void> {
	for (let i = 0; i < 4; i += 1) await tick();
	flushSync();
}

describe('the guest card', () => {
	it('leads with the heavy number and its context, and says from whom and how', () => {
		const card = draw(SwapReceiptCard, { receipt: guestReceipt(), onundo: vi.fn() });
		expect(said(card.querySelector('.headline')!)).toBe('Done');
		expect(said(card.querySelector('.figure')!)).toBe('1,065');
		expect(said(card.querySelector('.context')!)).toBe('files received, 30 GB, in 21 min');
		expect(said(card)).toContain(
			'From DESK-2F9A through NY-711, average 24 MB/s, the connection dropped once'
		);
	});

	it('lists the groups in the order Sift files things, each with how it was filed', () => {
		const card = draw(SwapReceiptCard, { receipt: guestReceipt() });
		const rows = [...card.querySelectorAll('.group .said')].map(said);
		expect(rows).toEqual([
			'Ava added to Ava',
			'Bryn created, 9 faces added',
			'Northlight added to Northlight, 6 usernames added'
		]);
		const link = card.querySelector<HTMLAnchorElement>('a.named');
		expect(link?.getAttribute('href')).toBe('/people/person-1');
		expect([...card.querySelectorAll('.badge .word')].map(said)).toEqual(['Done', 'Done', 'Done']);
	});

	it('says what was not taken and why, and where it landed', () => {
		const card = draw(SwapReceiptCard, { receipt: guestReceipt() });
		expect(said(card)).toContain(
			"Not taken Summer edits (51) skipped \u00b7 1 couldn't be imported \u00b7 203 already in library"
		);
		expect(said(card)).toContain('Location Swaps/Swap-825HYGXC');
	});

	it('puts Open the folder and Undo this swap at the end, and Undo only where it may', () => {
		const onopen = vi.fn();
		const card = draw(SwapReceiptCard, { receipt: guestReceipt(), onundo: vi.fn(), onopen });
		button(card, 'Open the folder').click();
		expect(onopen).toHaveBeenCalledOnce();
		expect(button(card, 'Undo this swap')).toBeTruthy();
	});

	it('after the Undo, says what was removed and offers it no more', () => {
		const card = draw(SwapReceiptCard, {
			receipt: guestReceipt({
				undo: {
					...UNDO,
					at: 1_790_002_000,
					files: 1065,
					from_disk: true,
					people: 1,
					sites: 0,
					in_use: 0,
					kept: 0
				},
				can_undo: false
			}),
			onundo: vi.fn(),
			onopen: vi.fn()
		});
		expect(said(card)).toContain(
			'Undone: 1,065 files removed from the library and deleted from disk.'
		);
		// What else went is folded under the line.
		expect(card.querySelector('details')?.textContent).toContain(
			'The undo also deleted 1 person that the swap created.'
		);
		expect(() => button(card, 'Undo this swap')).toThrow();
		expect(() => button(card, 'Open the folder')).toThrow();
		expect(card.querySelector('a.named')).toBeNull();
		expect([...card.querySelectorAll('.badge .word')].map(said)).toEqual([
			'Undone',
			'Undone',
			'Undone'
		]);
	});
});

describe('the numbers agree with each other', () => {
	it('counts the time from the first byte and says the wait at the code apart', () => {
		// 42 files, 543 MB, moving 45 s after three minutes at the code.
		const card = draw(SwapReceiptCard, {
			receipt: guestReceipt({
				files: 42,
				bytes: 543_000_000,
				seconds: 420,
				moving: 45,
				waited: 180,
				rate: 12_066_666.7,
				cut_offs: 0
			})
		});
		expect(said(card.querySelector('.context')!)).toBe('files received, 543 MB, in under a minute');
		expect(said(card)).toContain('average 12 MB/s');
		expect(said(card)).toContain('Joined 3 min before the first file.');
	});

	it('a host started before the first file says so, and a short wait says nothing', () => {
		const host = draw(SwapReceiptCard, {
			receipt: guestReceipt({ role: 'host', folder: null, can_undo: false, waited: 300 })
		});
		expect(said(host)).toContain('Started 5 min before the first file.');
		unmount(shown!);
		shown = undefined;
		const quick = draw(SwapReceiptCard, { receipt: guestReceipt({ waited: 5 }) });
		expect(said(quick)).not.toContain('before the first file');
	});

	it('a run cut off at its end says how long it sat cut off beside the count', () => {
		const card = draw(SwapReceiptCard, {
			receipt: guestReceipt({ moving: 420, cut_offs: 1, cut_seconds: 720 })
		});
		expect(said(card.querySelector('.context')!)).toBe('files received, 30 GB, in 7 min');
		expect(said(card)).toContain('the connection dropped once (12 min)');
		unmount(shown!);
		shown = undefined;
		const many = draw(SwapReceiptCard, { receipt: guestReceipt({ cut_offs: 13, cut_seconds: 9 }) });
		expect(said(many)).toContain('the connection dropped 13 times');
		expect(said(many)).not.toContain('dropped 13 times (');
	});

	it('an exchange gives the other way its own average and says the files it did not keep', () => {
		const card = draw(SwapReceiptCard, {
			receipt: guestReceipt({
				two_way: true,
				reason: 'ended by you',
				files: 13,
				bytes: 60_000_000,
				moving: 60,
				rate: 1_000_000,
				back_files: 971,
				back_bytes: 8_700_000_000,
				back_moving: 540,
				back_rate: 16_100_000,
				not_kept: 976,
				skipped: [],
				refused: 0,
				held: 0
			})
		});
		expect(said(card.querySelector('.context')!)).toBe('files received, 60 MB, in 1 min');
		expect(said(card)).toContain('And 971 files sent the other way, 8.7 GB, average 16 MB/s.');
		expect(said(card)).toContain('average 1.0 MB/s');
		expect(said(card)).toContain(
			'Not taken 976 files received and not kept, because the swap ended first'
		);
	});

	it('after an Undo, says what it kept and why, and keeps the Undo for files in use', () => {
		const card = draw(SwapReceiptCard, {
			receipt: guestReceipt({
				files: 42,
				undo: {
					...UNDO,
					at: 1_790_002_000,
					files: 30,
					from_disk: true,
					people: 0,
					sites: 0,
					in_use: 11,
					kept: 1
				},
				can_undo: true
			}),
			onundo: vi.fn()
		});
		expect(said(card)).toContain(
			'Undone: 30 files removed from the library and deleted from disk. 11 still in use, so undo again later to remove the rest.'
		);
		expect(card.querySelector('details')?.textContent).toContain(
			'1 kept, already in your library before the swap.'
		);
		expect(button(card, 'Undo this swap')).toBeTruthy();
	});
});

describe('what a count stands for', () => {
	const file = (name: string | null): ReceiptThing => ({
		kind: 'asset',
		id: name && `id-${name}`,
		name,
		gone: false,
		reason: null
	});
	const deleted = (kind: 'person' | 'site', name: string): ReceiptThing => ({
		...file(null),
		kind,
		name,
		gone: true
	});
	const refused = (name: string): ReceiptThing => ({
		...file(null),
		kind: 'received',
		name,
		reason: 'landing'
	});
	const one = (which: ReceiptListed['which'], thing: ReceiptThing): ReceiptListed => ({
		which,
		count: 1,
		opens: true,
		one: thing
	});
	const many = (which: ReceiptListed['which'], count: number): ReceiptListed => ({
		which,
		count,
		opens: true,
		one: null
	});
	const undone = (counts: Partial<typeof UNDO>, listed: ReceiptListed[]): HTMLElement =>
		draw(SwapReceiptCard, {
			receipt: guestReceipt({ undo: { ...UNDO, files: 9, ...counts }, listed })
		});
	const presses = (card: HTMLElement): number =>
		[...card.querySelectorAll('button')].filter((press) => said(press) === 'Show which').length;

	it('names one of each: a file here is a link, a deleted person or Site is plain words', () => {
		const card = undone({ in_use: 1, kept: 1, changed: 1, people: 1, sites: 1 }, [
			one('in_use', file('held.mp4')),
			one('kept', file('mine.jpg')),
			one('changed', file('edited.jpg')),
			one('people', deleted('person', 'Bryn Calloway')),
			one('sites', deleted('site', 'Clipyard'))
		]);
		const words = said(card);
		expect(words).toContain('held.mp4 is still in use, so undo again later to remove the file.');
		expect(words).toContain('mine.jpg was kept, already in your library before the swap.');
		expect(words).toContain('edited.jpg was kept, changed after the swap.');
		expect(words).toContain(
			'The undo also deleted Bryn Calloway and Clipyard, created by the swap.'
		);
		const links = [...card.querySelectorAll('a')].map((a) => [said(a), a.getAttribute('href')]);
		expect(links).toEqual([
			['held.mp4', '/asset/id-held.mp4'],
			['mine.jpg', '/asset/id-mine.jpg'],
			['edited.jpg', '/asset/id-edited.jpg']
		]);
		expect(card.querySelector('s')).toBeNull();
		expect(presses(card)).toBe(0);
	});

	it('counts several and opens each list, with what cannot be named counted under it', async () => {
		api.readListed.mockResolvedValue({
			files: [file('held.mp4'), file('open.mp4')],
			listed: 2,
			rest: ["1 more you can't be shown"]
		});
		const card = undone({ in_use: 3, people: 4, sites: 2 }, [
			many('in_use', 3),
			many('people', 4),
			many('sites', 2)
		]);
		expect(said(card)).toContain(
			'3 still in use, so undo again later to remove the rest. Show which'
		);
		expect(said(card)).toContain('The undo also deleted 4 people that the swap created.');
		expect(said(card)).toContain('The undo also deleted 2 Sites that the swap created.');
		expect(presses(card)).toBe(3);
		expect(api.readListed).not.toHaveBeenCalled();
		button(card, 'Show which').click();
		await settle();
		expect(api.readListed).toHaveBeenCalledWith('session-1', 'in_use', 0);
		expect([...card.querySelectorAll('.which li a')].map(said)).toEqual(['held.mp4', 'open.mp4']);
		expect(said(card.querySelector('.which')!)).toContain("1 more you can't be shown");
	});

	it('says one refused file by name with why, and several behind Show which', async () => {
		const alone = draw(SwapReceiptCard, {
			receipt: guestReceipt({ listed: [one('refused', refused('Clip 4'))] })
		});
		expect(said(alone)).toContain("Clip 4 couldn't be imported");
		expect(said(alone)).toContain("Clip 4: This file couldn't be added to your library.");
		unmount(shown!);
		shown = undefined;
		api.readListed.mockResolvedValue({ files: [refused('Clip 5')], listed: 1, rest: [] });
		const several = draw(SwapReceiptCard, {
			receipt: guestReceipt({ refused: 7, listed: [many('refused', 7)] })
		});
		expect(said(several)).toContain("7 couldn't be imported");
		button(several, 'Show which').click();
		await settle();
		expect(said(several.querySelector('.which li')!)).toBe(
			"Clip 5: This file couldn't be added to your library."
		);
	});

	it('never names what the reader cannot be shown', () => {
		const card = undone({ in_use: 1, people: 1 }, [
			one('in_use', file(null)),
			one('people', { ...file(null), kind: 'person' })
		]);
		expect(said(card)).toContain('A file is still in use');
		expect(said(card)).toContain('The undo also deleted a person, created by the swap.');
		expect(card.querySelectorAll('a')).toHaveLength(0);
	});

	it('says why each file stayed, and what was gone already', () => {
		const card = undone({ kept: 7 }, [
			many('moved', 2),
			many('stuck', 3),
			{ which: 'gone', count: 2, opens: false, one: null }
		]);
		expect(said(card)).toContain('2 kept, moved after the swap.');
		expect(said(card)).toContain("3 kept, because Sift couldn't delete the files.");
		expect(said(card)).toContain('2 files were already gone from your library.');
		expect(said(card)).not.toContain('already in your library before');
	});

	it('a receipt from before the names were kept says its counts and opens nothing', () => {
		const card = undone({ in_use: 1, kept: 2, changed: 3, people: 1, sites: 2 }, []);
		expect(said(card)).toContain("1 couldn't be imported");
		expect(said(card)).toContain('1 still in use, so undo again later to remove the rest.');
		expect(said(card)).toContain('2 kept, already in your library before the swap.');
		expect(said(card)).toContain('3 kept, changed after the swap.');
		expect(said(card)).toContain(
			'The undo also deleted 1 person and 2 Sites that the swap created.'
		);
		expect(presses(card)).toBe(0);
	});
});

describe('a group with no one name', () => {
	it('is said by its kind, and a receipt with no time says none', () => {
		const card = draw(SwapReceiptCard, {
			receipt: guestReceipt({
				seconds: null,
				groups: [
					{
						kind: 'loose',
						id: null,
						name: null,
						way: 'landed',
						files: 4,
						bytes: 4_000_000,
						filed: null,
						faces: 0,
						usernames: 0
					}
				]
			})
		});
		expect([...card.querySelectorAll('.group .said')].map(said)).toEqual(['Other files']);
		expect(said(card.querySelector('.context')!)).toBe('files received, 30 GB');
	});
});

describe('the host card', () => {
	it('says what was sent, to whom, and offers no Undo', () => {
		const receipt = guestReceipt({
			role: 'host',
			device: 'LAPTOP-7C1E',
			device_name: 'Hollis Danforth',
			folder: null,
			can_undo: false,
			skipped: [],
			refused: 0,
			held: 0,
			groups: guestReceipt().groups.map((one) => ({
				...one,
				way: 'sent' as const,
				filed: null,
				faces: 0,
				usernames: 0
			}))
		});
		const card = draw(SwapReceiptCard, { receipt, onundo: vi.fn(), onopen: vi.fn() });
		expect(said(card.querySelector('.context')!)).toBe('files sent, 30 GB, in 21 min');
		expect(said(card)).toContain('To Hollis Danforth (LAPTOP-7C1E) through NY-711');
		expect([...card.querySelectorAll('.group .said')].map(said)[0]).toBe('Ava sent');
		expect(said(card)).not.toContain('Not taken');
		expect(card.querySelectorAll('button')).toHaveLength(0);
	});
});

describe('the receipt read by its session', () => {
	it('asks once, then undoes, and draws what the server answered', async () => {
		api.readReceipt.mockResolvedValue(guestReceipt());
		api.undoSwap.mockResolvedValue(
			guestReceipt({
				undo: {
					...UNDO,
					at: 1_790_002_000,
					files: 1065,
					from_disk: true,
					people: 0,
					sites: 0,
					in_use: 0,
					kept: 0
				},
				can_undo: false
			})
		);
		const where = draw(SwapReceipt, { sessionId: 'session-1' });
		await settle();
		expect(api.readReceipt).toHaveBeenCalledWith('session-1');
		button(where, 'Undo this swap').click();
		flushSync();
		const dialog = document.querySelector('[role="alertdialog"]') as HTMLElement;
		expect(said(dialog)).toContain(
			"1,065 files are removed from the library, with the People and Sites the swap created that nothing else uses. The files are deleted from disk in Swaps/Swap-825HYGXC, and you can't reverse the undo."
		);
		expect(api.undoSwap).not.toHaveBeenCalled();
		(document.querySelector('.confirm') as HTMLButtonElement).click();
		await settle();
		expect(api.undoSwap).toHaveBeenCalledWith('session-1');
		expect(said(where)).toContain(
			'Undone: 1,065 files removed from the library and deleted from disk.'
		);
	});

	it('hands the Undo to a task: one toast, the card says so, and the bell of the queue reads it again', async () => {
		toasts.clear();
		api.readReceipt.mockResolvedValue(guestReceipt());
		api.undoSwap.mockResolvedValue(guestReceipt({ undoing: true, can_undo: false }));
		const where = draw(SwapReceipt, { sessionId: 'session-1' });
		await settle();
		button(where, 'Undo this swap').click();
		flushSync();
		(document.querySelector('.confirm') as HTMLButtonElement).click();
		await settle();
		const begun = 'Undoing this swap. Open Activity to follow the undo.';
		expect(toasts.items.map((one) => one.message)).toEqual([begun]);
		expect(said(where)).toContain(begun);
		expect(said(where)).not.toContain('Undo this swap');

		api.readReceipt.mockResolvedValue(
			guestReceipt({
				undo: {
					...UNDO,
					at: 1_790_002_000,
					files: 1065,
					from_disk: true,
					people: 0,
					sites: 0,
					in_use: 0,
					kept: 0
				},
				can_undo: false
			})
		);
		jobChanges.changed();
		await settle();
		expect(said(where)).toContain(
			'Undone: 1,065 files removed from the library and deleted from disk.'
		);
		jobChanges.changed();
		await settle();
		expect(api.readReceipt).toHaveBeenCalledTimes(2);
		expect(toasts.items).toHaveLength(1);
	});

	it('says a refused Undo under its press', async () => {
		api.readReceipt.mockResolvedValue(guestReceipt());
		api.undoSwap.mockRejectedValue(new ApiError(409, 'That swap has been undone already.'));
		const where = draw(SwapReceipt, { sessionId: 'session-1' });
		await settle();
		button(where, 'Undo this swap').click();
		flushSync();
		(document.querySelector('.confirm') as HTMLButtonElement).click();
		await settle();
		expect(said(where)).toContain('That swap has been undone already.');
	});

	it('opens the folder it landed in', async () => {
		api.readReceipt.mockResolvedValue(guestReceipt());
		const where = draw(SwapReceipt, { sessionId: 'session-1' });
		await settle();
		button(where, 'Open the folder').click();
		expect(api.goto).toHaveBeenCalledWith('/browse?in=folder-9');
	});

	it('keeps the receipt shown while its page reads the session again, and reads it once', async () => {
		/* The swap page reads its session on every bell and hands the same id down each time: the
		   receipt is read once and never empties into the skeleton. Another swap's id reads anew. */
		api.readReceipt.mockResolvedValue(guestReceipt());
		const props = $state({ sessionId: 'session-1', bell: 0 });
		host = document.createElement('div');
		document.body.append(host);
		shown = mount(SwapReceipt, {
			target: host,
			props: {
				get sessionId() {
					void props.bell;
					return props.sessionId;
				}
			}
		});
		await settle();
		for (let ring = 1; ring <= 5; ring++) {
			props.bell = ring;
			flushSync();
			expect(host.querySelector('.bone')).toBeNull();
			expect(said(host)).toContain('Undo this swap');
		}
		expect(api.readReceipt).toHaveBeenCalledTimes(1);
		api.readReceipt.mockResolvedValue(guestReceipt({ session_id: 'session-3' }));
		props.sessionId = 'session-3';
		await settle();
		expect(api.readReceipt).toHaveBeenLastCalledWith('session-3');
		expect(api.readReceipt).toHaveBeenCalledTimes(2);
	});

	it('looks again for a receipt still being written, then says there is none', async () => {
		vi.useFakeTimers();
		api.readReceipt.mockRejectedValue(new ApiError(404, 'Not found'));
		const where = draw(SwapReceipt, { sessionId: 'session-2' });
		await vi.advanceTimersByTimeAsync(0);
		expect(api.readReceipt).toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(2000);
		expect(api.readReceipt).toHaveBeenCalledTimes(2);
		await vi.advanceTimersByTimeAsync(2000);
		flushSync();
		expect(api.readReceipt).toHaveBeenCalledTimes(3);
		expect(said(where)).toContain('Sift kept no receipt for this swap.');
	});
});
