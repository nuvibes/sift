/*
 * The Remote, the phone's screen for driving what plays at the desk.
 *
 * What would be silent if it broke: an empty list drawn as a blank page, the chooser offering a
 * screen that is not there or driving another than the one picked, a Hidden file named, a quiet screen still pressable, a transport press
 * live for a verb its screen never offered (which the server refuses), a bar or drawer that rearranges
 * instead of dimming, a toggle sent as a flip rather than the state wanted, a choice sent as
 * anything but its place in the screen's own list, a wall's bar, cells or drawer missing, a
 * scrubber under Every cell that moves one cell, and a drawer that is not folded until opened.
 */
import { pressWithMouse } from '../../test-setup';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import type { ScreenOut } from './wire';

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

const mocked = vi.mocked(api);

/* The chooser's primitive captures the pointer, which jsdom does not implement. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

const Screen = (await import('./RemoteScreen.svelte')).default;
const { COPY, LOOP_STEPS, timerWords } = await import('./copy');
const { NOTHING_AFTER, NOTHING_BEFORE } = await import('$lib/components/player/Transport.svelte');

const PLAYER = [
	'player.playPause',
	'player.back',
	'player.forward',
	'player.seekTo',
	'player.previous',
	'player.next',
	'player.volumeTo',
	'player.mute'
] as const;

/** What a screen says about its drawer and lists when it has none. */
const NOTHING_MORE = {
	repeat: null,
	shuffle: null,
	loop_marks: 0,
	qualities: [],
	quality: null,
	favorite: null,
	count: null,
	timer: null,
	every_cell: false,
	cell_held: null,
	cell_muted: null,
	layouts: [],
	layout: null,
	presets: [],
	cell_files: []
} satisfies Partial<ScreenOut>;

function aScreen(extra: Partial<ScreenOut> = {}): ScreenOut {
	return {
		screen: 'screen-desk',
		label: 'The Sift app on Windows',
		surface: 'player',
		app: true,
		playing: true,
		position: 83,
		length: 1312,
		file: 'f1',
		hidden: false,
		volume: 70,
		muted: false,
		supports: [...PLAYER],
		acted_on: null,
		cells: 0,
		focused: null,
		...NOTHING_MORE,
		heard_seconds_ago: 0,
		controlled_by: [],
		...extra
	};
}

const aWall = (extra: Partial<ScreenOut> = {}) =>
	aScreen({
		screen: 'screen-wall',
		label: 'Chrome on Windows',
		surface: 'theater',
		app: false,
		file: null,
		supports: [
			'theater.pauseAll',
			'theater.muteAll',
			'theater.cell',
			'theater.everyCell',
			'theater.previous',
			'theater.next',
			'theater.pause',
			'theater.mute',
			'theater.repeat',
			'theater.shuffle',
			'theater.loop',
			'theater.layout',
			'theater.preset',
			'theater.solo'
		],
		cells: 4,
		focused: 1,
		cell_files: [
			{ file: 'f1', hidden: false },
			{ file: null, hidden: true },
			{ file: null, hidden: false },
			{ file: null, hidden: false }
		],
		layouts: ['single', 'side_by_side', 'side_by_side_by_side', 'grid'],
		layout: 3,
		presets: ['Evening', 'Rainy day'],
		...extra
	});

let listed: ScreenOut[] = [];
let host: HTMLElement | undefined;
let drawn: ReturnType<typeof mount> | undefined;

beforeEach(() => {
	vi.clearAllMocks();
	localStorage.clear();
	listed = [];
	mocked.get.mockImplementation(async (path: string) =>
		path === '/remote/screens'
			? { screens: listed, listed_for_seconds: 30 }
			: { filename: 'beach.mp4' }
	);
	mocked.post.mockResolvedValue({ id: 'c-1' });
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	host?.remove();
	document.body.innerHTML = '';
});

async function draw(screens: ScreenOut[]): Promise<HTMLElement> {
	listed = screens;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Screen, { target: host });
	flushSync();
	await vi.waitFor(() => expect(host!.querySelector('.stack, .skeleton')).toBeNull());
	await Promise.resolve();
	flushSync();
	return host;
}

/** The fold the drawer sits under, by the words on its press. */
function fold(root: HTMLElement): HTMLButtonElement | undefined {
	return [...root.querySelectorAll<HTMLButtonElement>('button[aria-expanded]')].find((button) =>
		button.textContent?.includes(COPY.drawer)
	);
}

/** The card for these screens, with the drawer's fold opened, as a thumb opens it. */
async function open(...screens: ScreenOut[]): Promise<HTMLElement> {
	const root = await draw(screens);
	const press = fold(root);
	if (press?.getAttribute('aria-expanded') === 'false') {
		press.click();
		flushSync();
	}
	return root;
}

/** The glyph-only controls, by the names they say out loud. */
function labels(root: HTMLElement): string[] {
	return [...root.querySelectorAll('.row button')]
		.map((button) => button.getAttribute('aria-label') ?? '')
		.filter(Boolean);
}

function press(root: HTMLElement, label: string): void {
	const button = root.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
	if (!button) throw new Error(`no button ${label}`);
	button.click();
	flushSync();
}

/** A press in a bar or a drawer, found by the word under its glyph. */
function worded(root: ParentNode, word: string): HTMLButtonElement {
	const found = [...root.querySelectorAll<HTMLButtonElement>('button')].find(
		(button) => button.querySelector('.label')?.textContent?.trim() === word
	);
	if (!found) throw new Error(`no press ${word}`);
	return found;
}

/** A drawer's words, in its order, each with whether it can be pressed. */
function drawer(root: HTMLElement): [string, boolean][] {
	const group = root.querySelector(`[role="group"][aria-label="${COPY.drawer}"]`);
	return [...(group?.querySelectorAll<HTMLButtonElement>('button') ?? [])].map((button) => [
		button.querySelector('.label')?.textContent?.trim() ?? '',
		!button.disabled
	]);
}

/** Open a menu: the library opens on pointerdown, not on click. */
function openMenu(button: HTMLElement): void {
	button.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
}

function menuRow(label: string): HTMLElement {
	const row = [
		...document.querySelectorAll<HTMLElement>(
			'[role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"]'
		)
	].find((one) => one.textContent?.includes(label));
	if (!row) throw new Error(`no row ${label}`);
	return row;
}

/** Every command sent, as the screen it went to and what it asked. */
function sent(): [string, unknown][] {
	return mocked.post.mock.calls.map(([path, options]) => [
		path.replace('/remote/screens/', '').replace('/commands', ''),
		(options as { body: unknown }).body
	]);
}

describe('the Remote screen', () => {
	it('says how a screen gets here when there is none', async () => {
		const root = await open();

		expect(root.textContent).toContain(COPY.emptyTitle);
		expect(root.querySelector('section[aria-label]')).toBeNull();
	});

	it("drives the one screen there is, with no chooser, and names its file through the phone's door", async () => {
		const root = await open(aScreen());

		expect(root.querySelector('.head [aria-haspopup="menu"]')).toBeNull();
		expect(root.querySelector('.head')?.textContent?.trim()).toBe('The Sift app on Windows');
		await vi.waitFor(() => {
			flushSync();
			expect(root.querySelector('section h2, section h3')?.textContent?.trim()).toBe('beach.mp4');
		});
		expect(labels(root)).toEqual([
			COPY.back,
			COPY.forward,
			COPY.notHere,
			COPY.previous,
			COPY.pause,
			COPY.next,
			COPY.notHere,
			COPY.mute,
			COPY.fill
		]);
		expect(root.querySelector(`.band.grow input[aria-label="${COPY.position}"]`)).not.toBeNull();
		expect(
			[...root.querySelectorAll('input[type="range"]')].map((one) => one.getAttribute('aria-label'))
		).toEqual([COPY.position, COPY.volume]);
	});

	it("draws every bar's five in one order, dimming with its reason what the screen did not offer", async () => {
		const root = await open(aScreen({ supports: ['player.playPause', 'player.fill'] }));
		const dimmed = (label: string) =>
			[...root.querySelectorAll<HTMLButtonElement>(`button[aria-label="${label}"]`)].map(
				(one) => one.disabled
			);

		expect(labels(root)).toEqual([
			COPY.notHere,
			NOTHING_BEFORE,
			COPY.pause,
			NOTHING_AFTER,
			COPY.notHere,
			COPY.fill
		]);
		expect(dimmed(COPY.notHere)).toEqual([true, true]);
		expect(dimmed(NOTHING_BEFORE)).toEqual([true]);
		expect(dimmed(NOTHING_AFTER)).toEqual([true]);
		expect(dimmed(COPY.pause)).toEqual([false]);
		expect(dimmed(COPY.fill)).toEqual([true]);
		expect(root.querySelector('input[type="range"]')).toBeNull();
	});

	it("draws the popout drawer's seven presses in its own order, dimming what the screen cannot do", async () => {
		const root = await open(aScreen({ supports: [...PLAYER, 'player.shuffle', 'player.loop'] }));

		expect(drawer(root)).toEqual([
			[COPY.clip, false],
			[COPY.screenshot, false],
			[COPY.quality, false],
			[COPY.randomize, false],
			[LOOP_STEPS[0], true],
			[COPY.saveLoop, false],
			[COPY.stats, false]
		]);
	});

	it('sends the state it wants, never a flip', async () => {
		const root = await open(aScreen({ playing: false, muted: true }));

		press(root, COPY.play);
		press(root, COPY.unmute);
		press(root, COPY.back);

		expect(sent()).toEqual([
			['screen-desk', { action: 'player.playPause', value: 1 }],
			['screen-desk', { action: 'player.mute', value: 0 }],
			['screen-desk', { action: 'player.back', value: 5 }]
		]);
	});

	it('sends the state it wants to a playing screen too: paused, not toggled', async () => {
		const root = await open(aScreen({ playing: true, muted: false }));

		press(root, COPY.pause);
		press(root, COPY.mute);

		expect(sent()).toEqual([
			['screen-desk', { action: 'player.playPause', value: 0 }],
			['screen-desk', { action: 'player.mute', value: 1 }]
		]);
	});

	it("sends the bar's and the drawer's presses as the desk reads them: the next repeat's place, the shuffle wanted, the loop", async () => {
		const root = await open(
			aScreen({
				supports: [
					...PLAYER,
					'player.repeat',
					'player.shuffle',
					'player.loop',
					'player.saveLoop',
					'player.random',
					'player.favorite',
					'player.count'
				],
				repeat: 'loop_all',
				shuffle: true,
				loop_marks: 2,
				favorite: false,
				count: 2
			})
		);

		expect(
			root.querySelector(`button[aria-label="${COPY.shuffle}"]`)?.getAttribute('aria-pressed')
		).toBe('true');
		press(root, 'Repeat all');
		press(root, COPY.shuffle);
		worded(root, LOOP_STEPS[2]).click();
		worded(root, COPY.saveLoop).click();
		worded(root, COPY.randomize).click();
		press(root, 'O counter: 2');
		press(root, 'Add to favorites');

		expect(sent()).toEqual([
			['screen-desk', { action: 'player.repeat', value: 2 }],
			['screen-desk', { action: 'player.shuffle', value: 0 }],
			['screen-desk', { action: 'player.loop', value: null }],
			['screen-desk', { action: 'player.saveLoop', value: null }],
			['screen-desk', { action: 'player.random', value: null }],
			['screen-desk', { action: 'player.count', value: null }],
			['screen-desk', { action: 'player.favorite', value: 1 }]
		]);
	});

	it('sends a size as its place in the list the screen reported', async () => {
		const root = await open(
			aScreen({
				supports: [...PLAYER, 'player.quality'],
				qualities: ['1080p', '720p', '480p'],
				quality: 0
			})
		);

		openMenu(worded(root, COPY.quality));
		menuRow('720p').click();
		flushSync();

		expect(sent()).toEqual([['screen-desk', { action: 'player.quality', value: 1 }]]);
	});

	/** A thumb on a slider: each value as it is dragged past, then where it is let go. */
	function dragged(root: HTMLElement, label: string, past: number[], letGo: number): void {
		const slider = root.querySelector<HTMLInputElement>(`input[aria-label="${label}"]`)!;
		for (const value of past) {
			slider.value = String(value);
			slider.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		}
		slider.value = String(letGo);
		slider.dispatchEvent(new Event('change', { bubbles: true }));
		flushSync();
	}

	it('sends a position once the thumb lets go, and shows the one held until then', async () => {
		const root = await draw([aScreen()]);
		dragged(root, COPY.position, [200, 300], 400);
		expect(sent()).toEqual([['screen-desk', { action: 'player.seekTo', value: 400 }]]);
		expect(root.querySelector('.times')?.textContent).toContain('6:40');
	});

	it('sends the volume as it is dragged, at most four times a second, and always where it is let go', async () => {
		const clock = vi.spyOn(performance, 'now').mockReturnValue(10_000);
		try {
			const root = await draw([aScreen()]);
			dragged(root, COPY.volume, [60, 50, 40], 30);
			expect(sent().map(([, body]) => body)).toEqual([
				{ action: 'player.volumeTo', value: 60 },
				{ action: 'player.volumeTo', value: 30 }
			]);
		} finally {
			clock.mockRestore();
		}
	});

	it('skips ahead, and puts what plays in the mini player', async () => {
		const root = await draw([aScreen({ supports: [...PLAYER, 'player.corner'] })]);
		press(root, COPY.forward);
		press(root, COPY.corner);
		expect(sent().map(([, body]) => body)).toEqual([
			{ action: 'player.forward', value: 5 },
			{ action: 'player.corner', value: null }
		]);
	});

	it('clips the length picked', async () => {
		const root = await open(aScreen({ supports: [...PLAYER, 'player.clip'] }));
		openMenu(worded(root, COPY.clip));
		menuRow('Last 30 seconds').click();
		expect(sent()).toEqual([['screen-desk', { action: 'player.clip', value: 30 }]]);
	});

	it("sends a wall's loop, its random file, its size and its timer from the drawer", async () => {
		const root = await open(
			aWall({
				supports: [...aWall().supports, 'theater.random', 'theater.quality', 'theater.timer'],
				qualities: ['1080p', '720p'],
				quality: 0,
				timer: 10
			})
		);
		worded(root, LOOP_STEPS[0]).click();
		worded(root, COPY.randomize).click();
		openMenu(worded(root, COPY.quality));
		menuRow('720p').click();
		flushSync();
		openMenu(worded(root, COPY.timer));
		expect(menuRow(timerWords(10)).getAttribute('aria-checked')).toBe('true');
		menuRow(timerWords(60)).click();
		expect(sent().map(([, body]) => body)).toEqual([
			{ action: 'theater.loop', value: null },
			{ action: 'theater.random', value: null },
			{ action: 'theater.quality', value: 1 },
			{ action: 'theater.timer', value: 60 }
		]);
	});

	it('says a wall has no Saved Layouts yet, on a row that cannot be pressed', async () => {
		const root = await open(aWall({ presets: [] }));
		openMenu(worded(root, COPY.presets));
		expect(menuRow(COPY.noPresets).getAttribute('aria-disabled')).toBe('true');
	});

	it("sends a wall's layout as its place in the list, and puts the sheet away", async () => {
		const root = await open(aWall());
		worded(root, COPY.layouts).click();
		flushSync();
		const sheet = () => document.querySelector<HTMLElement>('.layouts');
		await vi.waitFor(() => expect(sheet()).not.toBeNull());
		sheet()!.querySelectorAll<HTMLButtonElement>('button')[1].click();
		flushSync();
		expect(sent()).toEqual([['screen-wall', { action: 'theater.layout', value: 1 }]]);
	});

	it('chooses among exactly the screens there are, and drives the one picked', async () => {
		const root = await draw([
			aScreen(),
			aWall(),
			aScreen({ screen: 'screen-lap', label: 'Firefox on a Mac' })
		]);

		const trigger = root.querySelector<HTMLElement>('.head .ui-select');
		expect(trigger, 'no chooser with three screens').not.toBeNull();
		pressWithMouse(trigger);
		flushSync();
		const rows = [...document.querySelectorAll<HTMLElement>('.ui-select-item')];
		const words = (one: HTMLElement) => (one.textContent ?? '').replace(/[^\x20-\x7e]/g, '').trim();
		expect(rows.map(words)).toEqual([
			'The Sift app on Windows',
			`Chrome on Windows, ${COPY.wall}`,
			'Firefox on a Mac'
		]);
		const lap = rows[2];
		pressWithMouse(lap);
		flushSync();

		expect(root.querySelector('section[aria-label]')?.getAttribute('aria-label')).toBe(
			'Firefox on a Mac'
		);
		expect(root.textContent).not.toContain('All screens');
	});

	it('leads with what plays, and puts which screen and the wall under the sound, over More controls', async () => {
		const wall = aWall();
		const root = await draw([
			{ ...wall, supports: [...wall.supports, 'theater.seekTo', 'theater.volumeTo'] }
		]);
		const card = root.querySelector('section')!;
		const order = (selector: string): number => {
			const found = card.querySelector(selector);
			expect(found, selector).not.toBeNull();
			return [...card.querySelectorAll('*')].indexOf(found!);
		};
		const named = order('h2, h3');
		const scrub = order('input[type="range"]');
		const sound = order(`input[aria-label="${COPY.volume}"]`);
		const head = order('.head');
		const bar = order(`[role="group"][aria-label="${COPY.wall}"]`);
		const cells = order(`[role="group"][aria-label="${COPY.cells}"]`);
		const more = [...card.querySelectorAll('*')].indexOf(fold(root)!);
		expect(named).toBeLessThan(scrub);
		expect(scrub).toBeLessThan(sound);
		expect(sound, 'which screen sits above the sound').toBeLessThan(head);
		expect(head).toBeLessThan(bar);
		expect(bar).toBeLessThan(cells);
		expect(cells, 'the wall sits under More controls').toBeLessThan(more);
	});

	it('says where the switch is while a browser holds a player back, with screens or none', async () => {
		mocked.get.mockImplementation(async (path: string) =>
			path === '/remote/screens'
				? { screens: listed, listed_for_seconds: 30, not_offering: 1 }
				: { filename: 'beach.mp4' }
		);
		const none = await draw([]);
		expect(none.querySelector('.holding-back')?.textContent).toBe(COPY.notOffering);
		// The empty state's own sentence, in its column, and not a second line under it.
		expect(none.querySelector('.holding-back')?.closest('.empty')).not.toBeNull();
		expect(none.textContent).not.toContain(COPY.empty);
		expect(COPY.notOffering).toBe(
			"You're signed in on another browser, but it doesn't allow Remote. In that browser, turn on Settings > Playback > Remote > Let your phone control this browser."
		);
		unmount(drawn!);
		drawn = undefined;
		host?.remove();

		const one = await draw([aScreen()]);
		expect(one.querySelector('.holding-back')?.textContent).toBe(COPY.notOffering);
	});

	it('says nothing about a switch while no browser holds anything back', async () => {
		const root = await draw([aScreen()]);
		expect(root.querySelector('.holding-back')).toBeNull();
	});

	it('folds the drawer under its name until it is opened', async () => {
		const root = await draw([aScreen({ supports: [...PLAYER, 'player.random'] })]);

		const press = fold(root);
		expect(press?.getAttribute('aria-expanded')).toBe('false');
		expect(drawer(root)).toEqual([]);
		press!.click();
		flushSync();
		expect(drawer(root).map(([word]) => word)).toContain(COPY.randomize);
	});

	it("dims a wall's scrubber under Every cell, saying why, and sends no position", async () => {
		const root = await open(
			aWall({ every_cell: true, length: 90, supports: [...aWall().supports, 'theater.seekTo'] })
		);

		const slider = root.querySelector<HTMLInputElement>('input[type="range"]');
		expect(slider?.getAttribute('aria-label')).toBe(COPY.position);
		expect(slider?.disabled).toBe(true);
		expect(root.querySelector('.times')?.textContent?.trim()).toBe(COPY.positionOfEvery);

		// One cell chosen: the same scrubber, live, over that cell's own times.
		unmount(drawn!);
		host!.remove();
		const one = await open(
			aWall({ every_cell: false, length: 90, supports: [...aWall().supports, 'theater.seekTo'] })
		);
		expect(one.querySelector<HTMLInputElement>('input[type="range"]')?.disabled).toBe(false);
		expect(one.querySelector('.times')?.textContent).toContain('1:30');
	});

	it("drives a wall: its bar, its cells as a strip, and the chosen cell's own presses", async () => {
		const root = await open(
			aWall({ playing: true, muted: false, cell_held: false, cell_muted: true })
		);

		const strip = root.querySelector(`[role="group"][aria-label="${COPY.cells}"]`)!;
		const cells = [...strip.querySelectorAll('button')];
		expect(cells.map((one) => one.querySelector('.name')?.textContent?.trim())).toEqual([
			'Cell 1',
			'Cell 2',
			'Cell 3',
			'Cell 4',
			COPY.everyCell
		]);
		expect(cells[1].getAttribute('aria-pressed')).toBe('true');

		worded(root, COPY.pauseAll).click();
		cells[3].click();
		cells[4].click();
		press(root, COPY.pause);
		press(root, COPY.unmute);
		press(root, 'Repeat all');
		worded(root, COPY.solo).click();
		flushSync();

		expect(sent()).toEqual([
			['screen-wall', { action: 'theater.pauseAll', value: 1 }],
			['screen-wall', { action: 'theater.cell', value: 3 }],
			['screen-wall', { action: 'theater.everyCell', value: null }],
			['screen-wall', { action: 'theater.pause', value: 1 }],
			['screen-wall', { action: 'theater.mute', value: 0 }],
			['screen-wall', { action: 'theater.repeat', value: 2 }],
			['screen-wall', { action: 'theater.solo', value: null }]
		]);
	});

	it("asks for a cell's picture once the cell nears the screen, and not before", async () => {
		const waiting = new Map<Element, () => void>();
		class ByHand {
			constructor(readonly tell: IntersectionObserverCallback) {}
			observe(target: Element) {
				const entry = { target, isIntersecting: true } as IntersectionObserverEntry;
				waiting.set(target, () => this.tell([entry], this as never));
			}
			unobserve(target: Element) {
				waiting.delete(target);
			}
			disconnect() {}
		}
		vi.stubGlobal('IntersectionObserver', ByHand);
		try {
			const root = await open(aWall());
			const pictures = [...root.querySelectorAll<HTMLImageElement>('img.thumb')];
			expect(pictures.map((one) => one.getAttribute('src'))).toEqual([null, null]);

			waiting.get(pictures[0])?.();
			flushSync();
			expect(pictures[0].getAttribute('src')).toBe('/api/assets/f1/thumb');
			expect(pictures[1].getAttribute('src')).toBe(null);

			waiting.get(pictures[1])?.();
			flushSync();
			expect(pictures[1].getAttribute('src')).toMatch(/^data:image/);
		} finally {
			vi.unstubAllGlobals();
		}
	});

	it('draws a file with no thumbnail yet as an empty cell, never a broken picture', async () => {
		const root = await open(aWall());
		const before = root.querySelectorAll('.cells .thumb').length;
		const picture = root.querySelector<HTMLImageElement>('img.thumb')!;

		picture.dispatchEvent(new Event('error'));
		flushSync();

		expect(picture.isConnected).toBe(false);
		expect(root.querySelectorAll('.cells .thumb')).toHaveLength(before);
	});

	it("sends a wall's preset as its place in the wall's own list", async () => {
		const root = await open(aWall());

		openMenu(worded(root, COPY.presets));
		menuRow('Rainy day').click();
		flushSync();

		expect(sent()).toEqual([['screen-wall', { action: 'theater.preset', value: 1 }]]);
	});

	it('says Something hidden is playing, and asks for no name, for a file the phone keeps in Hidden', async () => {
		const root = await open(aScreen({ file: null, hidden: true }));

		expect(root.querySelector('section h2, section h3')?.textContent?.trim()).toBe(COPY.hidden);
		expect(mocked.get.mock.calls.map(([path]) => path)).toEqual(['/remote/screens']);
	});

	it('says only whether it plays when the list names no file', async () => {
		/* No file is both "nothing loaded" and "a file this phone cannot reach": the page guesses
		   neither. */
		const root = await open(aScreen({ file: null, playing: false }));

		expect(root.querySelector('section h2, section h3')?.textContent?.trim()).toBe(COPY.paused);
		expect(mocked.get.mock.calls.map(([path]) => path)).toEqual(['/remote/screens']);
	});

	it('drops a screen that went quiet', async () => {
		const root = await open(aScreen({ heard_seconds_ago: 31 }), aWall());

		expect(root.querySelector('.head [aria-haspopup="menu"]')).toBeNull();
		expect(root.querySelector('section[aria-label]')?.getAttribute('aria-label')).toBe(
			'Chrome on Windows'
		);
	});

	it("opens every tip of the player's rows above its control, clear of the row under it", async () => {
		const box = vi
			.spyOn(Element.prototype, 'getBoundingClientRect')
			.mockReturnValue(new DOMRect(150, 300, 44, 44));
		try {
			const root = await open(
				aScreen({ supports: ['player.playPause', 'player.back', 'player.seekTo'] })
			);
			const controls = [
				...root.querySelectorAll('.transport .wrap, .skips .wrap'),
				root.querySelector('.band')!.closest('.wrap')!
			];
			expect(controls.length).toBeGreaterThanOrEqual(7);
			const sides: (string | null | undefined)[] = [];
			for (const one of controls) {
				one.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
				await vi.waitFor(() => {
					flushSync();
					expect(document.querySelector('.bubble')).not.toBeNull();
				});
				sides.push(document.querySelector('.bubble')?.getAttribute('data-tip-side'));
				one.dispatchEvent(new PointerEvent('pointerleave'));
				flushSync();
			}
			expect(sides).toEqual(controls.map(() => 'top'));
		} finally {
			box.mockRestore();
		}
	});

	it('says in one line why a press was refused', async () => {
		const { ApiError } = await import('$lib/api/client');
		mocked.post.mockRejectedValue(
			new ApiError(409, 'That was already done.', "The screen can't use that control.")
		);
		const root = await open(aScreen());

		press(root, COPY.next);

		await vi.waitFor(() => {
			flushSync();
			expect(root.querySelector('.problem')?.textContent).toBe(
				"The screen can't use that control."
			);
		});
	});
});
