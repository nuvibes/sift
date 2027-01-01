import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { oneFaceSays } from '$lib/components/faces/verbs';

const who = vi.hoisted(() => ({ isAdmin: true }));
vi.mock('$lib/shell/session.svelte', () => ({ session: who }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), beforeNavigate: vi.fn() }));
vi.mock('$app/paths', () => ({ resolve: (path: string) => path }));

const A_FACE = {
	track_id: 'track-1',
	asset_id: 'asset-1',
	person_id: null,
	person_name: null,
	started_ms: 0,
	ended_ms: 2_000,
	picture_ms: 1_500,
	art: null,
	pile_id: null,
	pile_status: null
};

const setAsideFaces = vi.fn(async () => ({ changed: 1, skipped: 0, offered: 0 }));
const removeFaces = vi.fn(async () => ({ changed: 1, skipped: 0, offered: 0 }));

vi.mock('$lib/people/faces.svelte', () => ({
	facesOf: vi.fn(async () => ({ faces: [A_FACE], looked: true })),
	formatRange: () => '0:00 to 0:02',
	cropUrl: () => '/api/faces/track-1/crop',
	nameFaces: vi.fn(async () => ({ changed: 1, skipped: 0, offered: 0 })),
	rejectFace: vi.fn(async () => ({ changed: 1, decision_id: 'receipt-1' })),
	removeFaces: (...args: unknown[]) => removeFaces(...(args as [])),
	setAsideFaces: (...args: unknown[]) => setAsideFaces(...(args as []))
}));

const runNow = vi.fn(async () => {});
vi.mock('$lib/jobs/run-now.svelte', () => ({
	loadRunNowGroups: vi.fn(),
	runNow: (...args: unknown[]) => runNow(...(args as [])),
	runNowGroups: () => [
		{
			family: 'identify',
			label: 'Identify now',
			every: { key: 'identify:all', label: 'Identify all', help: '' },
			passes: [{ key: 'faces', label: 'Faces', help: 'Find the faces in these files.' }]
		}
	]
}));

vi.mock('$lib/people/people.svelte', () => ({
	peopleNamed: vi.fn(async () => []),
	people: { items: [], load: vi.fn(async () => {}), create: vi.fn(async () => ({})) }
}));

const stored = vi.hoisted(() => ({ state: {} as Record<string, string> }));
const put = vi.fn(async () => ({}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({ state: stored.state })),
		put: (...args: unknown[]) => put(...(args as [])),
		post: vi.fn(async () => ({}))
	},
	request: vi.fn(async () => ({})),
	ApiError: class extends Error {}
}));

import FacesInThis from './FacesInThis.svelte';
import source from './FacesInThis.svelte?raw';
import { facesOf } from '$lib/people/faces.svelte';
import { goto } from '$app/navigation';
import { pileHref } from '$lib/organize/addresses';
import { rereadInterfaceState } from '$lib/shell/interface-state.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	who.isAdmin = true;
	stored.state = {};
	rereadInterfaceState();
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
	for (const stale of document.querySelectorAll('.sheet, .veil')) stale.remove();
});

async function strip(extra: Record<string, unknown> = {}): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(FacesInThis, { target: host, props: { id: 'asset-1', ...extra } });
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
	return host;
}

function verb(label: string): HTMLElement | null {
	const found = host.querySelector(`.doings [aria-label="${label}"]`);
	return (found as HTMLElement | null)?.closest('button') ?? null;
}

function asking(): HTMLElement | null {
	return document.querySelector('.sheet');
}

function inAsking(what: string): HTMLElement | null {
	return document.querySelector(`.sheet ${what}`);
}

function press(element: HTMLElement | null): void {
	element?.click();
	flushSync();
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
}

function cardPress(): HTMLElement | null {
	return host.querySelector('.card .whole');
}

function ruleFor(selector: string): string {
	const style = /<style[^>]*>([\s\S]*?)<\/style>/.exec(source)?.[1] ?? '';
	const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
	return new RegExp(`\\n\\s*${escaped} \\{([^}]*)\\}`).exec(style)?.[1] ?? '';
}

describe('what the card is', () => {
	it('is ONE press over the whole card, with the name laid over it and the ground still the press', async () => {
		await strip({ seekable: true, onseek: () => {} });

		const press = cardPress();
		expect(press?.tagName).toBe('BUTTON');
		expect(press?.querySelector('img')).not.toBeNull();
		expect(press?.getAttribute('aria-label')).toBe('Play from 0:00 to 0:02');
		expect(host.querySelector('.card > .beside .who')).not.toBeNull();
		expect(press?.querySelector('.who')).toBeNull();

		expect(ruleFor('.card :global(.whole)')).toMatch(/grid-column: 1 \/ -1;/);
		expect(ruleFor('.beside')).toMatch(/grid-column: 2;/);
		expect(ruleFor('.beside')).toMatch(/pointer-events: none;/);
		expect(ruleFor('.goes')).toMatch(/pointer-events: auto;/);
	});

	it('plays from the moment of its picture, not the first frame the face was seen in', async () => {
		const onseek = vi.fn();
		await strip({ seekable: true, onseek });

		cardPress()?.click();

		expect(onseek).toHaveBeenCalledWith({ ms: 1_500 });
	});

	it('leaves the verbs outside that press, where a press on one is not a press on the card', async () => {
		await strip({ seekable: true, onseek: () => {} });

		const ignore = verb('Discard');

		expect(ignore).not.toBeNull();
		expect(ignore?.closest('.whole')).toBeNull();
		expect(host.querySelector('.card .doings')).not.toBeNull();
	});

	it('answers a right-click with nothing of its own, because every verb is already on it', async () => {
		await strip({ seekable: true, onseek: () => {} });

		expect(host.querySelector('[data-context-menu-trigger]')).toBeNull();

		const card = host.querySelector('.card') as HTMLElement;
		const wentThrough = card.dispatchEvent(
			new MouseEvent('contextmenu', { bubbles: true, cancelable: true })
		);
		await settle();

		expect(wentThrough).toBe(true);
		expect(document.querySelector('.ui-menu')).toBeNull();
		expect(verb('Discard')).not.toBeNull();
		expect(verb('Delete')).not.toBeNull();
	});

	it('draws no press at all on a file nothing can be played to', async () => {
		await strip();

		expect(host.querySelector('.card .whole')?.tagName).toBe('DIV');
	});

	it('reserves the room the verbs need from the verbs themselves', async () => {
		await strip({ seekable: true, onseek: () => {} });

		const card = host.querySelector('.card') as HTMLElement;
		const drawn = host.querySelectorAll('.doings button').length;

		expect(drawn).toBeGreaterThan(0);
		expect(card.style.getPropertyValue('--verbs')).toBe(String(drawn));
		expect(card.classList.contains('acting')).toBe(true);
	});
});

describe('the name on a card', () => {
	it("links a recognised person's name to their page", async () => {
		vi.mocked(facesOf).mockResolvedValueOnce({
			faces: [{ ...A_FACE, person_id: 'person-1', person_name: 'Wren Halloway' }],
			looked: true
		} as never);
		const onseek = vi.fn();
		await strip({ seekable: true, onseek });

		const name = host.querySelector('.who') as HTMLElement;
		expect(name.tagName).toBe('A');
		expect(name.getAttribute('href')).toBe('/people/person-1');
		expect(name.textContent).toBe('Wren Halloway');
		expect(name.closest('button')).toBeNull();

		cardPress()?.click();
		expect(onseek).toHaveBeenCalledWith({ ms: 1_500 });
	});

	it("opens an unnamed face's group from its words, where Show the face group goes", async () => {
		const grouped = { ...A_FACE, pile_id: 'pile-9', pile_status: 'open' };
		vi.mocked(facesOf).mockResolvedValueOnce({ faces: [grouped], looked: true } as never);
		await strip({ seekable: true, onseek: () => {} });

		const name = host.querySelector('.who') as HTMLElement;
		expect(name.tagName).toBe('A');
		expect(name.textContent).toBe('Not named yet');
		expect(name.getAttribute('href')).toBe(pileHref({ id: 'pile-9', status: 'open' }));

		press(verb('Show the face group'));
		await settle();
		expect(vi.mocked(goto)).toHaveBeenCalledWith(name.getAttribute('href'));
	});

	it('leaves the words of a face with no name and no group as words', async () => {
		await strip({ seekable: true, onseek: () => {} });

		const name = host.querySelector('.who') as HTMLElement;
		expect(name.tagName).toBe('SPAN');
		expect(name.textContent).toBe('No name yet');
		expect(host.querySelector('.beside a')).toBeNull();
	});

	it('says why a face turned away from the camera waits: Sift only asks about it', async () => {
		vi.mocked(facesOf).mockResolvedValueOnce({
			faces: [{ ...A_FACE, turned: true }],
			looked: true
		} as never);
		await strip({ seekable: true, onseek: () => {} });

		const mark = host.querySelector('.naming .turned [aria-label]');
		expect(mark?.getAttribute('aria-label')).toBe('Turned too far from the camera');
		expect(host.querySelector('.beside > .turned')).toBeNull();
	});

	it('says nothing of the kind about a face that is not turned', async () => {
		await strip({ seekable: true, onseek: () => {} });

		expect(host.querySelector('.turned')).toBeNull();
	});

	it('draws no door to a group that is gone', async () => {
		vi.mocked(facesOf).mockResolvedValueOnce({
			faces: [{ ...A_FACE, pile_id: 'pile-9', pile_status: null }],
			looked: true
		} as never);
		await strip();

		expect(host.querySelector('.beside a')).toBeNull();
		expect(verb('Show the face group')?.hasAttribute('disabled')).toBe(true);
		expect(cardPress()?.tagName).toBe('DIV');
	});
});

describe('a file never looked at for faces', () => {
	it('says so, with the press that looks', async () => {
		vi.mocked(facesOf).mockResolvedValueOnce({ faces: [], looked: false } as never);
		await strip();
		expect(host.querySelector('.unlooked')?.textContent).toContain(
			"Sift hasn't checked this file for faces yet"
		);
		const button = [...host.querySelectorAll('.unlooked button')].find(
			(one) => one.textContent?.trim() === 'Identify now'
		) as HTMLElement;
		press(button);
		expect(runNow).toHaveBeenCalledWith(['asset-1'], 'faces');
	});

	it('says so to a guest without the press', async () => {
		who.isAdmin = false;
		vi.mocked(facesOf).mockResolvedValueOnce({ faces: [], looked: false } as never);
		await strip();
		expect(host.querySelector('.unlooked')?.textContent).toContain(
			"Sift hasn't checked this file for faces yet"
		);
		expect(host.querySelector('.unlooked button')).toBeNull();
	});

	it('says why no look is coming, without the press, where the read gave up for good', async () => {
		const why = "This version of Sift doesn't process the CineForm format.";
		vi.mocked(facesOf).mockResolvedValueOnce({ faces: [], looked: false, why_not: why } as never);
		await strip();
		expect(host.querySelector('.unlooked')?.textContent).toContain(why);
		expect(host.querySelector('.unlooked')?.textContent).not.toContain("hasn't looked");
		expect(host.querySelector('.unlooked button')).toBeNull();
	});

	it('says nothing of a file looked at with nobody found', async () => {
		vi.mocked(facesOf).mockResolvedValueOnce({ faces: [], looked: true } as never);
		await strip();
		expect(host.querySelector('.faces')).toBeNull();
	});
});

describe('the cards on the strip', () => {
	const PRESSES = ['Show the face group', 'Add as Person', 'Clear the name', 'Discard', 'Delete'];

	it('carry the same presses whatever each face can take, the ones it cannot disabled', async () => {
		vi.mocked(facesOf).mockResolvedValueOnce({
			faces: [
				{ ...A_FACE, track_id: 't-grouped', pile_id: 'pile-9', pile_status: 'open' },
				{ ...A_FACE, track_id: 't-alone', turned: true },
				{ ...A_FACE, track_id: 't-named', person_id: 'person-1', person_name: 'Wren Halloway' }
			],
			looked: true
		} as never);
		await strip({ seekable: true, onseek: () => {} });

		const cards = [...host.querySelectorAll('.card')] as HTMLElement[];
		const shapes = cards.map((card) =>
			[...card.querySelectorAll('.doings button')].map((one) =>
				one.getAttribute('aria-label')?.replace(' Wren Halloway', '')
			)
		);
		const NAMED = ['Show this Person', ...PRESSES.slice(1)];
		expect(shapes).toEqual([PRESSES, PRESSES, NAMED]);
		expect(cards.map((card) => card.style.getPropertyValue('--verbs'))).toEqual(['5', '5', '5']);

		const off = (card: HTMLElement) =>
			[...card.querySelectorAll('.doings button:disabled')].map((one) =>
				one.getAttribute('aria-label')
			);
		expect(off(cards[0])).toEqual(['Clear the name']);
		expect(off(cards[1])).toEqual(['Show the face group', 'Clear the name']);
		expect(off(cards[2])).toEqual([]);
	});

	it("takes a named or suggested face's group press to the person, the name's own address", async () => {
		for (const attribution of ['confirmed', 'suggested']) {
			vi.mocked(facesOf).mockResolvedValueOnce({
				faces: [{ ...A_FACE, person_id: 'person-1', person_name: 'Wren Halloway', attribution }],
				looked: true
			} as never);
			await strip();
			expect(verb('Show the face group')).toBeNull();
			press(verb('Show this Person'));
			await settle();
			expect(vi.mocked(goto)).toHaveBeenLastCalledWith('/people/person-1');
			unmount(mounted!);
			mounted = null;
			host.remove();
		}
	});

	it('says a face turned away is why it is in no group', async () => {
		vi.mocked(facesOf).mockResolvedValueOnce({
			faces: [{ ...A_FACE, turned: true }],
			looked: true
		} as never);
		await strip();
		const disabled = verb('Show the face group') as HTMLElement;
		expect(disabled.hasAttribute('disabled')).toBe(true);
		disabled
			.closest('.target')
			?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
		const hint = await vi.waitFor(() => {
			flushSync();
			const shown = document.querySelector('[role="tooltip"]');
			expect(shown, 'no tooltip yet').not.toBeNull();
			return shown;
		});
		expect(hint?.querySelector('.heading')?.textContent).toBe('Show the face group');
		expect(hint?.textContent).toContain('Turned too far from the camera.');
	});

	it('says why a press cannot act, in its tooltip', async () => {
		await strip();
		const disabled = verb('Show the face group') as HTMLElement;
		disabled
			.closest('.target')
			?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
		await vi.waitFor(() => {
			flushSync();
			expect(document.querySelector('[role="tooltip"]')?.textContent).toContain(
				'Not in a group yet. Sift groups this face the next time Identify runs.'
			);
		});
	});

	it('stretches every card to the tallest, so the presses stand on one line', () => {
		expect(ruleFor('li')).toContain('display: flex');
		expect(ruleFor('li > .card')).toContain('flex: 1');
	});
});

describe('the mark beside the name', () => {
	async function named(attribution: string | null): Promise<HTMLElement> {
		vi.mocked(facesOf).mockResolvedValueOnce({
			faces: [
				{
					...A_FACE,
					person_id: 'person-1',
					person_name: 'Wren Halloway',
					attribution
				}
			],
			looked: true
		} as never);
		return strip();
	}

	it.each(['matched', 'confirmed'])('names a %s face and nothing else', async (how) => {
		const root = await named(how as 'matched' | 'confirmed');

		expect(root.querySelector('.naming .who')?.textContent?.trim()).toBe('Wren Halloway');
		expect(root.querySelector('.naming .face-mark')).toBeNull();
		expect(root.textContent).not.toContain('Named by Sift');
		expect(root.textContent).not.toContain('Suggested by Sift');
	});

	it('marks a name Sift is asking about, in the words the tabs use', async () => {
		const root = await named('suggested');

		expect(root.querySelector('.naming .who')?.textContent?.trim()).toBe('Wren Halloway');
		const mark = root.querySelector('.naming .face-mark [role="img"]');
		expect(mark?.getAttribute('aria-label')).toBe('Needs your input');
	});
});

describe("Don't ask me again before I discard or delete a face", () => {
	it('asks before ignoring one', async () => {
		await strip();

		press(verb('Discard'));

		expect(asking()?.textContent).toContain('Discard this face?');
		expect(setAsideFaces).not.toHaveBeenCalled();
	});

	it('asks before deleting one', async () => {
		await strip();

		press(verb('Delete'));

		expect(asking()?.textContent).toContain('Delete this face?');
		expect(removeFaces).not.toHaveBeenCalled();
	});

	it('draws the destructive verb with no box of its own', async () => {
		await strip();

		expect(verb('Delete')?.className).toContain('danger-ghost');
		expect(verb('Delete')?.className).not.toContain('danger-quiet');
	});

	it.each([
		['Discard', 'Stop Sift from asking who this is. You can restore the face in Discarded groups.'],
		[
			'Delete',
			"Permanently delete this if it isn't a face, or if it's too blurry to recognize. This doesn't change the file."
		]
	])('says on %s what it will do, and asks in the same words', async (label, sentence) => {
		await strip();

		verb(label)
			?.closest('.wrap')
			?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		await vi.waitFor(() =>
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe(sentence)
		);
		expect(verb(label)?.getAttribute('aria-label')).toBe(label);

		press(verb(label));
		expect(asking()?.textContent).toContain(sentence);
	});

	it('keeps the plain name on a verb that has no sentence of its own', () => {
		expect(oneFaceSays('name')).toBeUndefined();
		expect(oneFaceSays('show-group')).toBeUndefined();
	});
});

describe("the card's verbs", () => {
	it('draws every glyph at the size the button gives it, and Delete last and apart', async () => {
		await strip();
		const buttons = [...host.querySelectorAll('.doings button')];
		expect(buttons.length).toBeGreaterThan(1);
		expect(host.querySelectorAll('.doings .icon.size-16')).toHaveLength(0);
		expect(host.querySelectorAll('.doings .icon.size-18').length).toBe(buttons.length);
		expect(buttons.at(-1)?.getAttribute('aria-label')).toBe('Delete');
		expect(verb('Delete')?.closest('.apart')).not.toBeNull();
		expect(verb('Discard')?.closest('.apart')).toBeNull();
	});
});

describe('the offer to stop being asked', () => {
	it('writes nothing when the question is answered without ticking it', async () => {
		await strip();
		press(verb('Discard'));

		press(inAsking('button.confirm'));
		await settle();

		expect(setAsideFaces).toHaveBeenCalledTimes(1);
		expect(put).not.toHaveBeenCalled();
	});

	it('writes nothing when the box is ticked and the question is then cancelled', async () => {
		await strip();
		press(verb('Delete'));

		press(inAsking('.tick'));
		press(inAsking('button.cancel'));

		expect(removeFaces).not.toHaveBeenCalled();
		expect(put).not.toHaveBeenCalled();
	});

	it('is ONE answer: ticked on Discard, and Delete stops asking too', async () => {
		await strip();
		press(verb('Discard'));
		press(inAsking('.tick'));
		press(inAsking('button.confirm'));
		await settle();

		expect(put).toHaveBeenCalledTimes(1);

		press(verb('Delete'));

		expect(asking()).toBeNull();
		expect(removeFaces).toHaveBeenCalledTimes(1);
	});

	it('skips both questions for an account that answered on another machine', async () => {
		stored.state = { 'confirm.face_removal': 'skip' };
		await strip();

		press(verb('Discard'));
		await settle();
		press(verb('Delete'));

		expect(asking()).toBeNull();
		expect(setAsideFaces).toHaveBeenCalledTimes(1);
		expect(removeFaces).toHaveBeenCalledTimes(1);
	});
});

describe('a record read again for the same file', () => {
	it('keeps the faces drawn, and asks again only when the file is another one', async () => {
		const shown = $state({ record: { id: 'asset-1', views: 0 } });
		host = document.createElement('div');
		document.body.append(host);
		mounted = mount(FacesInThis, {
			target: host,
			props: {
				get id() {
					return shown.record.id;
				}
			}
		});
		await settle();
		expect(facesOf).toHaveBeenCalledTimes(1);
		expect(host.querySelectorAll('.card').length).toBe(1);

		const seen: number[] = [];
		const watch = new MutationObserver(() => seen.push(host.querySelectorAll('.card').length));
		watch.observe(host, { childList: true, subtree: true });
		shown.record = { id: 'asset-1', views: 1 };
		flushSync();
		await settle();
		watch.disconnect();

		expect(facesOf).toHaveBeenCalledTimes(1);
		expect(seen).not.toContain(0);
		expect(host.querySelectorAll('.card').length).toBe(1);

		shown.record = { id: 'asset-2', views: 0 };
		flushSync();
		await settle();
		expect(facesOf).toHaveBeenCalledTimes(2);
		expect(vi.mocked(facesOf).mock.calls[1][0]).toBe('asset-2');
	});
});
