/* "These groups may be her": the card, its ticks, and what each answer sends.
 *
 * The card is the one place a whole GROUP is asked about (the server's `ToCheckKind.MAY_BE`). What
 * is pinned here is what the two answers are ABOUT: Yes is the ticked groups and the faces the card
 * showed of them (the faces the server confirms) and No is every group on the card.
 */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words as readable } from '$lib/design/testing.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn(), pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	page: { params: {}, url: new URL('http://sift.test/organize/faces'), state: {} },
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));

import MayBeCard from './MayBeCard.svelte';
import source from './MayBeCard.svelte?raw';
import type { components } from '$lib/api/schema';

type MayBeFace = components['schemas']['MayBeGroup']['faces'][number];

/* The four fields the card draws of a face; the wire carries fourteen, so the stand-in is cast. */
function face(id: string): MayBeFace {
	return {
		track_id: id,
		asset_id: `asset-${id}`,
		started_ms: 0,
		ended_ms: 0
	} as unknown as MayBeFace;
}

/* Invented for this file, as the rule for a fixture in this repo asks. */
function card() {
	return {
		kind: 'may_be' as const,
		asked: [] as { by: 'match'; faces: number }[],
		id: 'person-1',
		size: 12,
		person_name: 'Wren Halloway',
		best: 0.58,
		faces: [],
		person_id: null,
		source: null,
		status: null,
		also_like: null,
		pair: [],
		groups: [
			{
				pile_id: 'close',
				size: 47,
				likeness: 0.58,
				ticked: true,
				faces: [face('c1'), face('c2')],
				reasons: [
					{
						kind: 'likeness',
						folder_id: null,
						folder_name: null,
						in_folder: null,
						group_files: null,
						box_names: [] as string[]
					}
				]
			},
			{
				pile_id: 'folder',
				size: 12,
				likeness: 0.2,
				ticked: true,
				faces: [face('f1')],
				reasons: [
					{
						kind: 'folder',
						folder_id: 'dir-1',
						folder_name: 'Wren Halloway',
						in_folder: 41,
						group_files: 47,
						box_names: [] as string[]
					}
				]
			},
			{
				pile_id: 'doubtful',
				size: 6,
				likeness: 0.37,
				ticked: false,
				faces: [face('d1')],
				reasons: [
					{
						kind: 'likeness',
						folder_id: null,
						folder_name: null,
						in_folder: null,
						group_files: null,
						box_names: [] as string[]
					}
				]
			}
		]
	};
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	// The menu is portalled to the end of the document, so removing the host leaves it behind.
	document.body.innerHTML = '';
});

function render(onyes = vi.fn(), onno = vi.fn(), drawn = card()) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(MayBeCard, {
		target: host,
		props: { card: drawn, busy: false, answering: false, onyes, onno }
	}) as Record<string, unknown>;
	flushSync();
	return { onyes, onno };
}

function rows(): HTMLButtonElement[] {
	return [...host.querySelectorAll<HTMLButtonElement>('.ticks button[aria-pressed]')];
}

/** The words under the question: the guide, then why the groups are here. */
function told(): string {
	return host.querySelector('.told')?.textContent ?? '';
}

function yes(): HTMLButtonElement {
	const lead = host.querySelector<HTMLButtonElement>('.answers .lead button');
	if (!lead) throw new Error('the card has no Yes');
	return lead;
}

it('asks about every group, closest first, with the ticks the server started them at', () => {
	render();

	expect(readable(host.querySelector('h3') as HTMLElement)).toBe(
		'These 3 groups could be Wren Halloway'
	);
	expect(rows().map((row) => readable(row))).toEqual([
		'47 faces \u00b7 58%',
		'12 faces',
		'6 faces \u00b7 37%'
	]);
	expect(rows().map((row) => row.getAttribute('aria-pressed'))).toEqual(['true', 'true', 'false']);
	// The folder's sentence, said once for the card under the question.
	expect(host.querySelector('.told')?.textContent).toContain(
		'Some of these files are in the folder Wren Halloway, which Sift added to Wren Halloway.'
	);
});

it('says each reason once, however many groups it is true of', () => {
	/* The same sentence for every group would be the card repeating itself; a group carries only
	   its own numbers. */
	const drawn = card();
	const starter = {
		kind: 'stash-box',
		folder_id: null,
		folder_name: null,
		in_folder: null,
		group_files: null,
		box_names: [] as string[]
	};
	drawn.groups = drawn.groups.map((group) => ({ ...group, reasons: [starter] }));
	render(vi.fn(), vi.fn(), drawn);

	expect(told().split('Sift compared these groups to')).toHaveLength(2);
	expect(told()).toContain(
		"Sift compared these groups to a stash-box's pictures of Wren Halloway, because you haven't confirmed any of their faces yet."
	);
});

it("opens each group's own review, face by face, and offers the closest one's in its menu", async () => {
	const { goto } = await import('$app/navigation');
	render();

	const links = [...host.querySelectorAll<HTMLAnchorElement>('.strips a.faces')];
	expect(links.map((one) => one.getAttribute('href'))).toEqual([
		'/organize/may-be/person-1/close',
		'/organize/may-be/person-1/folder',
		'/organize/may-be/person-1/doubtful'
	]);

	const door = host.querySelector<HTMLButtonElement>('.answers .trail button');
	door?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const review = [...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')].find(
		(one) => readable(one) === 'Review each face'
	);
	review?.click();

	expect(goto).toHaveBeenCalledWith('/organize/may-be/person-1/close');
});

it('says Yes about the ticked groups and the faces it showed of them, and no others', () => {
	const { onyes } = render();

	rows()[0].click();
	flushSync();
	yes().click();

	expect(onyes).toHaveBeenCalledWith(['folder'], ['f1']);
});

it('cannot say Yes about nothing', () => {
	render();

	rows()[0].click();
	rows()[1].click();
	flushSync();

	expect(yes().disabled).toBe(true);
});

it('says No about every group on the card, ticked or not', () => {
	const { onno } = render();

	const door = host.querySelector<HTMLButtonElement>('.answers .trail button');
	if (!door) throw new Error('the card has no menu half');
	door.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const no = [...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')].find(
		(one) => readable(one) === 'No'
	);
	if (!no) throw new Error('no row reading No');
	no.click();

	expect(onno).toHaveBeenCalledWith(['close', 'folder', 'doubtful']);
});

it("says a group was compared with a stash-box's pictures, with the percentage it came to", () => {
	/*
	 * Somebody known by starter pictures alone: the likeness is to the box's pictures of her,
	 * weaker evidence than her own faces, and the card says so under the group.
	 */
	const drawn = card();
	drawn.groups = [
		{
			...drawn.groups[0],
			reasons: [
				{
					kind: 'stash-box',
					folder_id: null,
					folder_name: null,
					in_folder: null,
					group_files: null,
					box_names: ['Northlight']
				}
			]
		}
	];
	render(vi.fn(), vi.fn(), drawn);

	expect(rows().map((row) => readable(row))).toEqual(['47 faces \u00b7 58%']);
	expect(told()).toContain(
		"Sift compared these groups to Northlight's pictures of Wren Halloway, because you haven't confirmed any of their faces yet."
	);
});

it('names every stash-box the pictures came from, once each', () => {
	const drawn = card();
	const from = (box_names: string[]) => ({
		kind: 'stash-box',
		folder_id: null,
		folder_name: null,
		in_folder: null,
		group_files: null,
		box_names
	});
	drawn.groups = drawn.groups.map((group, index) => ({
		...group,
		reasons: [from(index === 0 ? ['Southwind', 'Northlight'] : ['Northlight'])]
	}));
	render(vi.fn(), vi.fn(), drawn);

	expect(told().split('Sift compared these groups to')).toHaveLength(2);
	expect(told()).toContain(
		"Sift compared these groups to Northlight's and Southwind's pictures of Wren Halloway, because you haven't confirmed any of their faces yet."
	);
});

it('says what to do with one group in words that fit one', () => {
	const drawn = card();
	drawn.groups = [drawn.groups[0]];
	render(vi.fn(), vi.fn(), drawn);

	expect(readable(host.querySelector('h3') as HTMLElement)).toBe(
		'This group could be Wren Halloway'
	);
	expect(readable(host.querySelector('.detail') as HTMLElement)).toBe(
		"Deselect the group if it isn't Wren Halloway."
	);
});

it('draws the closest three groups and counts the rest into her own questions', () => {
	const drawn = card();
	const extra = drawn.groups[2];
	drawn.groups = [
		...drawn.groups,
		...[1, 2, 3, 4].map((n) => ({ ...extra, pile_id: `more-${n}` }))
	];
	const { onno } = render(vi.fn(), vi.fn(), drawn);

	expect(rows()).toHaveLength(3);
	expect(host.querySelector('.section-heading')?.textContent?.trim()).toBe(
		'These 3 groups could be Wren Halloway'
	);
	const more = host.querySelector<HTMLAnchorElement>('a.others');
	expect(more?.textContent?.trim()).toBe('and 4 more');
	expect(more?.getAttribute('href')).toBe(
		'/organize/known-people/person-1?show=suggested&via=faces'
	);
	// No is about the groups drawn, never the ones nobody saw.
	host
		.querySelector<HTMLButtonElement>('.answers .trail button')
		?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	[...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')]
		.find((one) => readable(one) === 'No')
		?.click();
	expect(onno).toHaveBeenCalledWith(['close', 'folder', 'doubtful']);
});

it('says nothing more under a card of three groups or fewer', () => {
	render();

	expect(host.querySelector('a.others')).toBeNull();
});

it('shares the one strip of twelve between the groups, and says Yes about only the faces it drew', () => {
	/* Two rows of six, split into a block per group: three groups of four cells, two across, so the
	   card is the height of a question card beside it. */
	const drawn = card();
	drawn.groups[0] = {
		...drawn.groups[0],
		faces: ['c1', 'c2', 'c3', 'c4', 'c5', 'c6'].map(face)
	};
	const { onyes } = render(vi.fn(), vi.fn(), drawn);

	const strips = [...host.querySelectorAll<HTMLElement>('.strips a.faces')];
	expect(strips.map((one) => one.children.length)).toEqual([4, 4, 4]);
	expect(strips.every((one) => one.classList.contains('across-2'))).toBe(true);
	// 47 faces in four cells: three crops and the count of the rest.
	expect(strips[0].querySelector('.more')?.textContent).toBe('+44');

	rows()[1].click();
	flushSync();
	yes().click();
	expect(onyes).toHaveBeenCalledWith(['close'], ['c1', 'c2', 'c3']);
});

it('opens her own questions on a press on its ground', () => {
	render();

	expect(host.querySelector('.card')?.classList.contains('opens')).toBe(true);
});

it('reaches her own questions from the keyboard through its question, the one link to them', () => {
	render();

	const links = [...host.querySelectorAll<HTMLAnchorElement>('a')].filter(
		(one) => one.getAttribute('href') === '/organize/known-people/person-1?show=suggested&via=faces'
	);
	expect(links, 'no link reaches what a press on the card opens').toHaveLength(1);
	expect(links[0].closest('.section-heading')).not.toBeNull();
	expect(readable(links[0])).toBe('These 3 groups could be Wren Halloway');
});

it('leaves the question as words where "and N more" already links there', () => {
	const drawn = card();
	drawn.groups = [...drawn.groups, { ...drawn.groups[2], pile_id: 'more-1' }];
	render(vi.fn(), vi.fn(), drawn);

	const links = [...host.querySelectorAll<HTMLAnchorElement>('a')].filter(
		(one) => one.getAttribute('href') === '/organize/known-people/person-1?show=suggested&via=faces'
	);
	expect(links).toHaveLength(1);
	expect(links[0].classList.contains('others')).toBe(true);
});

it('wraps the line beside a tick, so the likeness is never cut', () => {
	const rule = /\n\t\.count \{[^}]*\}/.exec(source)?.[0];
	expect(rule, 'no rule for the line beside a tick').toBeTruthy();
	expect(rule).not.toMatch(/nowrap|ellipsis|overflow: hidden/);
});
