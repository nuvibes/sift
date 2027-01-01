import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const detach = vi.fn();
const attached = vi.fn();

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return {
		...real,
		attach: (_element: unknown, plan: unknown) => {
			attached(plan);
			return { detach };
		}
	};
});

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) },
	fetchInSession: vi.fn(async () => ({ ok: true }))
}));

import CellView from './CellView.svelte';
import { session } from '$lib/shell/session.svelte';
import { api } from '$lib/api/client';
import { Cell, type Playable } from '$lib/theater/cell.svelte';
import { Wall } from '$lib/theater/wall.svelte';
import { fileFacts } from '$lib/design/testing.svelte';
import { ASSUMED } from '$lib/theater/fit';
import { PICTURE_SECONDS, restFor } from '$lib/player/dwell.svelte';
import { STALL_MS, STALLED_WORDS } from '$lib/theater/stall';
import { REPAIRED_WORDS } from '$lib/player/facts';
import { CHOOSE_WORDS } from './CellSays.svelte';

const PLAN = {
	route: 'direct' as const,
	reason: '',
	copy_kind: null,
	url: '/api/assets/a/stream',
	scale_height: null,
	projected_realtime: null,
	streamable: true,
	duration_ms: 1000,
	resume_ms: null,
	view_at_ms: 2000,
	qualities: [],
	unreadable: null,
	scan_queued: false
};

function playable(id: string, kind: string): Playable {
	return {
		id,
		media_type: kind,
		duration_ms: 1000,
		thumb: true,
		width: 1920,
		height: 1080,
		art: null,
		original_filename: null,
		favorite: false,
		rating: null,
		concealed: false
	};
}

let host: HTMLElement;
let running: Record<string, unknown>;

function show(kind: string) {
	const wall = new Wall();
	const cell = wall.all[0];
	cell.playing = playable('a', kind);
	cell.plan = PLAN;
	cell.state = 'ready';

	host = document.createElement('div');
	document.body.append(host);
	running = mount(CellView, {
		target: host,
		props: {
			wall,
			cell,
			index: 0,
			marksUp: true,
			chromeUp: true,
			numbered: true,
			onpick: () => {},
			onfullscreen: () => {},
			place: '1 / 1 / span 1 / span 1'
		}
	});
	flushSync();
	return { wall, cell };
}

beforeEach(() => {
	detach.mockClear();
	attached.mockClear();
	vi.useFakeTimers();
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
});

afterEach(() => {
	if (running) void unmount(running);
	host?.remove();
	vi.useRealTimers();
});

describe('a cell that found nothing', () => {
	function said(source: string, admin: boolean): string {
		session.viewer = { role: admin ? 'admin' : 'guest' } as typeof session.viewer;
		const { cell } = show('video');
		cell.playing = null;
		cell.plan = null;
		cell.source = source;
		cell.state = 'nothing_here';
		flushSync();
		return host.textContent ?? '';
	}

	it('tells a guest with nothing shared so, and does not blame the cell', () => {
		const words = said('', false);
		expect(words).toContain('Nobody has shared anything with you yet.');
		expect(words).not.toContain("No files match this cell's filters.");
	});

	it('tells an admin with no files to add some', () => {
		expect(said('', true)).toContain('No files yet. Click Add to choose files or paste a link.');
	});

	it('still names the setting when the cell is set to something', () => {
		expect(said('tags:beach', false)).toContain("No files match this cell's filters.");
	});
});

describe('a file the element refuses', () => {
	it('is told to the cell once, though the element and the attachment both say it', () => {
		const { cell } = show('video');
		const refused = vi.spyOn(cell, 'refused').mockResolvedValue(undefined);
		const element = host.querySelector('video') as HTMLVideoElement;

		element.dispatchEvent(new Event('error'));
		element.dispatchEvent(new Event('error'));

		expect(refused).toHaveBeenCalledTimes(1);
	});

	it('attaches the conversion asked for the same file, and its refusal is heard again', () => {
		const { cell } = show('video');
		const refused = vi.spyOn(cell, 'refused').mockResolvedValue(undefined);
		const element = host.querySelector('video') as HTMLVideoElement;
		element.dispatchEvent(new Event('error'));
		attached.mockClear();

		cell.plan = {
			...PLAN,
			route: 'transcode',
			url: '/api/assets/a/hls/index.m3u8?route=transcode'
		};
		flushSync();
		element.dispatchEvent(new Event('error'));

		expect(attached, 'the same file at a new address was not attached').toHaveBeenCalledTimes(1);
		expect(refused).toHaveBeenCalledTimes(2);
	});
});

describe('letting go of the stream', () => {
	it('lets go when the cell moves to a photograph', () => {
		const { cell } = show('video');
		expect(host.querySelector('video')).not.toBeNull();

		cell.playing = playable('b', 'image');
		flushSync();

		expect(host.querySelector('video'), 'the video element is still there').toBeNull();
		expect(detach, 'the stream behind a replaced picture was never released').toHaveBeenCalled();
	});

	it('lets go when the cell moves to another video', () => {
		const { cell } = show('video');

		cell.playing = playable('b', 'video');
		flushSync();

		expect(detach).toHaveBeenCalled();
	});

	it('lets go when the cell is emptied', () => {
		const { cell } = show('video');

		cell.release();
		flushSync();

		expect(detach).toHaveBeenCalled();
	});
});

describe('what the element is told', () => {
	it("is handed every value Sift decides, rather than the browser's own answers", () => {
		show('video');
		const video = host.querySelector('video') as HTMLVideoElement;

		expect(video.loop, 'the element was left to decide whether to repeat').toBe(false);
		expect(video.autoplay, 'the element was left to decide when to start').toBe(false);
		expect(video.muted, 'a cell was not silent to begin with').toBe(true);
		expect(video.preload).toBe('none');
	});
});

describe('pressing the picture', () => {
	function press(video: HTMLElement, times: number) {
		// quirk: Svelte delegates common events to the root, so a test event that does not bubble reaches no handler
		video.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: times }));
		if (times > 1) video.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
	}

	it('chooses this cell, and leaves playback exactly as it was', () => {
		const { wall, cell } = show('video');
		wall.focused = 1;
		const before = { wall: wall.paused, cell: cell.paused };
		const video = host.querySelector('video') as HTMLVideoElement;

		press(video, 1);
		flushSync();

		expect(wall.focused, 'a press did not choose the cell it landed on').toBe(0);
		expect(
			{ wall: wall.paused, cell: cell.paused },
			'a press on a cell changed what was playing'
		).toEqual(before);
	});

	it('chooses it with no delay at all', () => {
		const { wall } = show('video');
		wall.focused = 1;
		const video = host.querySelector('video') as HTMLVideoElement;

		press(video, 1);
		flushSync();

		expect(wall.focused).toBe(0);
	});

	it('fills the screen on two, and leaves playback where it was', () => {
		let filled = 0;
		const wall = new Wall();
		const cell = wall.all[0];
		cell.playing = playable('a', 'video');
		cell.plan = PLAN;
		cell.state = 'ready';
		host = document.createElement('div');
		document.body.append(host);
		running = mount(CellView, {
			target: host,
			props: {
				wall,
				cell,
				index: 0,
				marksUp: true,
				chromeUp: true,
				numbered: true,
				onpick: () => {},
				onfullscreen: () => (filled += 1),
				place: '1 / 1 / span 1 / span 1'
			}
		});
		flushSync();

		const video = host.querySelector('video') as HTMLVideoElement;
		const before = { wall: wall.paused, cell: cell.paused };

		press(video, 2);
		vi.advanceTimersByTime(400);
		flushSync();

		expect(filled, 'two presses did not fill the screen').toBe(1);
		expect(
			{ wall: wall.paused, cell: cell.paused },
			'filling the screen changed what was playing'
		).toEqual(before);
	});
});

function pictureLoads(): void {
	const image = host.querySelector('.still img') as HTMLImageElement;
	Object.defineProperty(image, 'naturalWidth', { value: 600, configurable: true });
	Object.defineProperty(image, 'naturalHeight', { value: 800, configurable: true });
	image.dispatchEvent(new Event('load'));
	flushSync();
}

describe('a photograph on a cell', () => {
	function showing() {
		const { wall, cell } = show('image');
		const ended = vi.spyOn(cell, 'ended').mockResolvedValue(undefined);
		wall.paused = false;
		flushSync();
		return { wall, cell, ended };
	}

	it('rests as long as the player rests on one, from the moment it is on screen, and ends', () => {
		const { ended } = showing();
		vi.advanceTimersByTime(60_000);
		expect(ended, 'it rested before there was a picture').not.toHaveBeenCalled();

		pictureLoads();
		vi.advanceTimersByTime(PICTURE_SECONDS * 1000 - 1);
		expect(ended).not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(ended).toHaveBeenCalledTimes(1);
	});

	for (const [who, hold] of [
		['the wall', (wall: Wall, _cell: Cell, on: boolean) => (wall.paused = on)],
		['its cell', (_wall: Wall, cell: Cell, on: boolean) => (cell.paused = on)]
	] as const) {
		it(`stays while ${who} is paused, and gets its whole rest again when played`, () => {
			const { wall, cell, ended } = showing();
			pictureLoads();
			vi.advanceTimersByTime(PICTURE_SECONDS * 1000 - 1);
			hold(wall, cell, true);
			flushSync();
			vi.advanceTimersByTime(3_600_000);
			expect(ended, 'a paused picture moved on').not.toHaveBeenCalled();

			hold(wall, cell, false);
			flushSync();
			vi.advanceTimersByTime(PICTURE_SECONDS * 1000 - 1);
			expect(ended).not.toHaveBeenCalled();
			vi.advanceTimersByTime(1);
			expect(ended).toHaveBeenCalledTimes(1);
		});
	}

	it('ends again after an end that left it in place, so a later choice is taken up', async () => {
		const { ended } = showing();
		pictureLoads();
		await vi.advanceTimersByTimeAsync(PICTURE_SECONDS * 3000);
		expect(ended).toHaveBeenCalledTimes(3);
	});

	it('stays as long as the timer of its cell instead, where one is set', () => {
		const { cell, ended } = showing();
		const advance = vi.spyOn(cell, 'advance').mockResolvedValue(undefined);
		cell.timerSeconds = 9;
		flushSync();
		pictureLoads();
		vi.advanceTimersByTime(8_999);
		expect(ended).not.toHaveBeenCalled();
		expect(advance).not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(advance).toHaveBeenCalledTimes(1);
	});

	it('looks for the next file while it is on screen, and leaves no playhead to skip', () => {
		const { cell } = showing();
		const started = vi.spyOn(cell, 'started');
		pictureLoads();
		expect(started).toHaveBeenCalledTimes(1);
		expect(cell.seek).toBeNull();
	});

	it("fills the screen with the wall on two presses, never with the cell's picture alone", () => {
		const onfullscreen = vi.fn();
		showing();
		void unmount(running);
		const wall = new Wall();
		wall.all[0].playing = playable('a', 'image');
		wall.all[0].plan = PLAN;
		wall.all[0].state = 'ready';
		running = mount(CellView, {
			target: host,
			props: {
				wall,
				cell: wall.all[0],
				index: 0,
				marksUp: true,
				chromeUp: true,
				numbered: true,
				onpick: () => {},
				onfullscreen,
				place: '1 / 1 / span 1 / span 1'
			}
		});
		flushSync();
		const alone = vi.fn(async () => {});
		Object.defineProperty(HTMLElement.prototype, 'requestFullscreen', {
			value: alone,
			configurable: true
		});
		host.querySelector('.still img')?.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
		expect(onfullscreen).toHaveBeenCalledTimes(1);
		expect(alone).not.toHaveBeenCalled();
	});

	it('is told to the cell as failed once neither the file nor its copy can be drawn', async () => {
		const { cell } = showing();
		const refused = vi.spyOn(cell, 'refused').mockResolvedValue(undefined);
		const failing = () => host.querySelector('.still img')?.dispatchEvent(new Event('error'));

		failing();
		await vi.advanceTimersByTimeAsync(0);
		flushSync();
		expect(host.querySelector('.still img')?.getAttribute('src')).toContain('/rendition');
		await vi.advanceTimersByTimeAsync(PICTURE_SECONDS * 2000);
		expect(refused, 'given up on while the copy was still coming').not.toHaveBeenCalled();

		failing();
		await vi.advanceTimersByTimeAsync(PICTURE_SECONDS * 1000);
		expect(refused).toHaveBeenCalledTimes(1);
	});

	it('is a button named as the cell is, since it holds only the picture', () => {
		const { wall } = show('image');
		wall.focused = 1;
		const button = host.querySelector('button.still') as HTMLButtonElement;

		expect(button, 'the photograph is not on a button').not.toBeNull();
		expect(button.getAttribute('aria-label')).toBe('Cell 1');
		expect(button.textContent?.trim(), 'the button has words of its own after all').toBe('');

		button.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }));
		flushSync();
		expect(wall.focused, 'the named button does not choose its cell').toBe(0);
	});
});

describe('the shape the player measured', () => {
	it('is written onto the cell, which draws itself from it', () => {
		const { cell } = show('video');
		const video = host.querySelector('video') as HTMLVideoElement;
		Object.defineProperty(video, 'videoWidth', { value: 1440 });
		Object.defineProperty(video, 'videoHeight', { value: 1920 });

		video.dispatchEvent(new Event('loadedmetadata'));
		flushSync();

		expect(cell.measured).toEqual({ file: 'a', width: 1440, height: 1920 });
		const section = host.querySelector('section.cell') as HTMLElement;
		expect(section.style.getPropertyValue('--shape')).toBe(`${1440 / 1920}`);
	});
});

describe('the facts panel', () => {
	const SHARED = [
		'Aspect ratio',
		'Bit depth',
		'Bitrate',
		'Buffered ahead',
		'Codec',
		'Container',
		'Dimensions',
		'Frame rate',
		'Length',
		'Playback',
		'Playing at',
		'Position',
		'Size on disk'
	];

	function open(cell: Cell) {
		cell.factsOpen = true;
		flushSync();
		return host.querySelector('[aria-label="Stats for nerds, cell 1"]') as HTMLElement;
	}

	function lines(panel: HTMLElement): Record<string, string> {
		const terms = [...panel.querySelectorAll('dt')].map((dt) => dt.textContent?.trim() ?? '');
		const values = [...panel.querySelectorAll('dd')].map((dd) => dd.textContent?.trim() ?? '');
		return Object.fromEntries(terms.map((term, at) => [term, values[at]]));
	}

	it('is shut until it is asked for', () => {
		show('video');
		expect(host.querySelector('[aria-label="Stats for nerds, cell 1"]')).toBeNull();
	});

	it('shows every line the player shows, in the player order', () => {
		const { cell } = show('video');
		const panel = open(cell);
		expect(panel, 'the cell asked for the panel and none was drawn').not.toBeNull();

		const terms = [...panel.querySelectorAll('dt')].map((dt) => dt.textContent?.trim());
		expect(terms.slice(0, SHARED.length)).toEqual(SHARED);
	});

	it("adds the cell's own two lines at the end, and nothing else", () => {
		const { cell } = show('video');
		cell.source = 'tag:cars';
		flushSync();

		const said = lines(open(cell));
		expect(Object.keys(said)).toEqual([...SHARED, 'Source', 'State']);
		expect(said.Source).toBe('tag:cars');
		expect(said.State).toBe('ready');
	});

	it('fills the lines about the file from what the cell fetched, in the player words', () => {
		const { cell } = show('video');
		cell.facts = {
			width: 1920,
			height: 1080,
			container: 'mkv',
			size_bytes: 12_000_000,
			vcodec: 'h264',
			acodec: 'aac',
			fps: 60,
			bit_depth: 10
		};
		cell.plan = { ...PLAN, route: 'transcode' };
		flushSync();

		const said = lines(open(cell));
		expect(said).toMatchObject({
			'Aspect ratio': '16:9',
			'Bit depth': '10-bit',
			Codec: 'H.264 / AAC',
			Container: 'mkv',
			Dimensions: '1920 x 1080',
			'Frame rate': '60 fps',
			Playback: 'Transcoding',
			'Size on disk': '12 MB'
		});
	});

	it('says "Unknown" rather than the last file\'s facts while the next one is arriving', () => {
		const { cell } = show('video');
		cell.facts = fileFacts({ container: 'mp4', vcodec: 'av1' });
		flushSync();
		expect(lines(open(cell)).Container).toBe('mp4');

		cell.facts = null;
		flushSync();
		const panel = host.querySelector('[aria-label="Stats for nerds, cell 1"]') as HTMLElement;
		expect(lines(panel).Container).toBe('Unknown');
	});
});

describe('pressing a cell with nothing in it', () => {
	function nothing(state: 'nothing_here' | 'empty' | 'stopped' | 'failed') {
		const wall = new Wall();
		const cell = wall.all[0];
		cell.playing = null;
		cell.state = state;

		host = document.createElement('div');
		document.body.append(host);
		running = mount(CellView, {
			target: host,
			props: {
				wall,
				cell,
				index: 0,
				marksUp: true,
				chromeUp: true,
				numbered: true,
				onpick: () => {},
				onfullscreen: () => {},
				place: '1 / 1 / span 1 / span 1'
			}
		});
		flushSync();
		return { wall, cell };
	}

	function sentence(): HTMLElement {
		const button = host.querySelector('button.say-press');
		if (!button) throw new Error('the cell drew no pressable overlay');
		return button as HTMLElement;
	}

	it('chooses this cell when the words on it are pressed', () => {
		const { wall } = nothing('nothing_here');
		wall.focused = 1;

		sentence().dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }));
		flushSync();

		expect(wall.focused, 'a press on a cell with nothing in it chose nothing').toBe(0);
	});

	it('fills the screen on two, having chosen it', () => {
		let filled = 0;
		const wall = new Wall();
		const cell = wall.all[0];
		cell.playing = null;
		cell.state = 'nothing_here';
		host = document.createElement('div');
		document.body.append(host);
		running = mount(CellView, {
			target: host,
			props: {
				wall,
				cell,
				index: 0,
				marksUp: true,
				chromeUp: true,
				numbered: true,
				onpick: () => {},
				onfullscreen: () => (filled += 1),
				place: '1 / 1 / span 1 / span 1'
			}
		});
		flushSync();
		wall.focused = 1;

		const button = sentence();
		button.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 2 }));
		button.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
		flushSync();

		expect(wall.focused).toBe(0);
		expect(filled, 'a double press on an empty cell did not fill the screen').toBe(1);
	});

	it('gives the cell the shape the WALL assumes, so it has a width to be pressed in', () => {
		nothing('nothing_here');
		const cell = host.querySelector('section.cell') as HTMLElement;
		expect(cell.style.getPropertyValue('--shape'), 'an empty cell was left with no shape').toBe(
			`${ASSUMED}`
		);
	});

	it("says Sift can't connect to the files, not that the setting matched nothing, when that is why", () => {
		const { cell } = nothing('nothing_here');
		cell.source = 'tags:beach';
		flushSync();
		expect(sentence().textContent).toContain("No files match this cell's filters.");

		cell.unreachable = true;
		flushSync();
		expect(sentence().textContent?.replace(/\s+/g, ' ')).toContain(
			"Sift can't find this cell's files. They may have been moved, or their drive may not be connected."
		);
	});

	it('is a real button, so the keyboard reaches it', () => {
		nothing('nothing_here');
		expect(sentence().tagName).toBe('BUTTON');
	});

	it.each(['empty', 'stopped', 'failed'] as const)(
		'is pressable while the cell says %s, not only when it has run out',
		(state) => {
			const { wall } = nothing(state);
			wall.focused = 1;

			sentence().dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }));
			flushSync();

			expect(wall.focused).toBe(0);
		}
	);
});

describe('the mark saying this cell is being converted', () => {
	function mark() {
		return host.querySelector('[aria-label^="Why "]');
	}

	it('is there while this cell is converting', () => {
		const { cell } = show('video');
		cell.plan = { ...PLAN, route: 'transcode', reason: "Your browser can't play H265." };
		flushSync();

		expect(mark()).not.toBeNull();
	});

	it('says what the SERVER said, not a sentence of its own', () => {
		const { cell } = show('video');
		cell.plan = { ...PLAN, route: 'transcode', reason: "Your browser can't play H265." };
		flushSync();

		expect(host.textContent).toContain("Your browser can't play H265.");
	});

	it('is absent on a cell playing the file as it is', () => {
		const { cell } = show('video');
		cell.plan = { ...PLAN, route: 'direct' };
		flushSync();

		expect(mark()).toBeNull();
	});

	it("says so on a cell playing a repackaged copy, in the server's words", () => {
		const { cell } = show('video');
		cell.plan = {
			...PLAN,
			route: 'remux',
			reason: "Your browser can't open this type of file, so Sift is playing a repackaged copy."
		};
		cell.repair = null;
		flushSync();

		expect(mark()).not.toBeNull();
		expect(host.textContent).toContain('Sift is playing a repackaged copy');
	});

	it('IS there for a file whose sound is stored far from its picture', () => {
		const { cell } = show('video');
		cell.plan = {
			...PLAN,
			route: 'remux',
			reason: REPAIRED_WORDS
		};
		cell.repair = 'repaired';
		flushSync();

		expect(mark()).not.toBeNull();
		expect(host.textContent).toContain(
			'This is an optimized copy that plays smoothly when you skip'
		);
	});

	it('says the copy is still being MADE while it is', () => {
		const { cell } = show('video');
		cell.repair = 'pending';
		flushSync();

		expect(host.textContent).toContain(
			'This video may stutter when you skip through it until Sift finishes creating an optimized copy'
		);
	});

	it('says the repair is switched off, without a link a wall cannot follow', () => {
		const { cell } = show('video');
		cell.repair = 'off';
		flushSync();

		expect(host.textContent).toContain('turn on Repair videos that stutter when skipping');
		expect(host.textContent).not.toContain('Turn it on');
	});

	it('lets a CONVERSION win over the file, because it is what is happening now', () => {
		const { cell } = show('video');
		cell.plan = { ...PLAN, route: 'transcode', reason: "Your browser can't play H265." };
		cell.repair = 'repaired';
		flushSync();

		expect(host.textContent).toContain("Your browser can't play H265.");
	});

	it('is absent on a photograph', () => {
		const { cell } = show('image');
		cell.plan = { ...PLAN, route: 'transcode' };
		cell.repair = 'repaired';
		flushSync();

		expect(mark()).toBeNull();
	});

	it('is absent on an empty cell', () => {
		const { cell } = show('video');
		cell.plan = { ...PLAN, route: 'transcode' };
		cell.playing = null;
		flushSync();

		expect(mark()).toBeNull();
	});
});

describe('handing the wall between hosts', () => {
	it('comes back where it was: a handoff at 12 s resumes at 12 s', () => {
		const { wall, cell } = show('video');
		const first = host.querySelector('video') as HTMLVideoElement;
		first.currentTime = 12;
		first.dispatchEvent(new Event('timeupdate'));

		void unmount(running);
		expect(cell.resumeAt).toBe(12);

		host = document.createElement('div');
		document.body.append(host);
		running = mount(CellView, {
			target: host,
			props: {
				wall,
				cell,
				index: 0,
				marksUp: true,
				chromeUp: true,
				numbered: true,
				onpick: () => {},
				onfullscreen: () => {},
				place: '1 / 1 / span 1 / span 1'
			}
		});
		flushSync();
		const second = host.querySelector('video') as HTMLVideoElement;
		second.dispatchEvent(new Event('loadedmetadata'));

		expect(second.currentTime).toBe(12);
		expect(cell.resumeAt).toBeNull();
	});

	it('writes nothing back for a clip that had not started', () => {
		const { cell } = show('video');

		void unmount(running);

		expect(cell.resumeAt).toBeNull();
	});
});

describe('what a cell records about the picture it showed', () => {
	function sittings() {
		return vi
			.mocked(api.post)
			.mock.calls.filter((call) => String(call[0]).endsWith('/view'))
			.map((call) => (call[1] as { body: Record<string, unknown> }).body);
	}

	for (const [kind, called] of [
		['image', 'a photograph'],
		['gif', 'a GIF']
	]) {
		it(`records the time ${called} was on screen, in Theater`, () => {
			vi.mocked(api.post).mockClear();
			let clock = 1_000;
			vi.spyOn(performance, 'now').mockImplementation(() => clock);
			const { wall } = show(kind);
			wall.paused = false;
			flushSync();

			pictureLoads();
			clock += 5_000;
			void unmount(running);
			running = undefined as unknown as Record<string, unknown>;

			expect(sittings()).toHaveLength(1);
			expect(sittings()[0]).toMatchObject({ watch_ms: 5_000, screen: 'theater' });
		});
	}

	it('does not count the time a held wall sat with a picture on it', () => {
		vi.mocked(api.post).mockClear();
		let clock = 1_000;
		vi.spyOn(performance, 'now').mockImplementation(() => clock);
		const { wall } = show('image');
		expect(wall.paused).toBe(true);

		pictureLoads();
		clock += 60_000;
		void unmount(running);
		running = undefined as unknown as Record<string, unknown>;

		expect(sittings(), 'an hour of a held wall is not an hour of anybody looking').toEqual([]);
	});
});

describe('a GIF on a cell', () => {
	it('stands still while the wall is paused, and moves when it is played', () => {
		const { wall } = show('gif');
		const image = () => host.querySelector('.still img') as HTMLImageElement;
		pictureLoads();
		expect(image().classList.contains('hidden'), 'it moves on a paused wall').toBe(true);
		expect(host.querySelector('.still canvas:not(.hidden)')).not.toBeNull();

		wall.togglePause();
		flushSync();
		expect(image().classList.contains('hidden')).toBe(false);
		expect(host.querySelector('.still canvas')).toBeNull();
	});

	it('ends after its own length, on a cell with a timer too, and never while its cell is paused', () => {
		const length = restFor('gif', 1000, { pictures: false }) as number;
		const { wall, cell } = show('gif');
		const ended = vi.spyOn(cell, 'ended').mockResolvedValue(undefined);
		cell.timerSeconds = 600;
		wall.paused = false;
		cell.paused = true;
		flushSync();
		pictureLoads();
		vi.advanceTimersByTime(length * 5);
		expect(ended).not.toHaveBeenCalled();

		cell.paused = false;
		flushSync();
		vi.advanceTimersByTime(length - 1);
		expect(ended).not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(ended).toHaveBeenCalledTimes(1);
	});
});

describe('a cell with nothing in it', () => {
	function empty(chosen: () => void = () => {}) {
		const wall = new Wall();
		const cell = wall.all[0];

		host = document.createElement('div');
		document.body.append(host);
		running = mount(CellView, {
			target: host,
			props: {
				wall,
				cell,
				index: 0,
				marksUp: true,
				chromeUp: true,
				numbered: true,
				onpick: () => {},
				onchoose: chosen,
				onfullscreen: () => {},
				place: '1 / 1 / span 1 / span 1'
			}
		});
		flushSync();
		return { wall, cell };
	}

	it('asks to be pointed at something when the wall is not opening', () => {
		empty();

		expect(host.textContent).toContain(CHOOSE_WORDS);
		expect(CHOOSE_WORDS).toBe('Choose what plays here');
	});

	it('opens the filter panel on this cell when pressed, by pointer or by Enter', () => {
		let chose = 0;
		const { wall } = empty(() => (chose += 1));
		wall.focused = 1;
		const press = host.querySelector<HTMLButtonElement>('button.say-press');

		press?.click();
		flushSync();
		expect(chose, 'a press on an empty cell opened nothing').toBe(1);
		expect(wall.focused, 'the panel opened on another cell').toBe(0);
		expect(press?.tagName).toBe('BUTTON');
		expect(press?.getAttribute('aria-label')).toBe(`${CHOOSE_WORDS}, cell 1`);
	});

	it('says nothing on a wall waiting for its start', async () => {
		const { wall } = empty();

		await wall.open();
		flushSync();

		expect(wall.waiting, 'the fixture is not a waiting wall').toBe(true);
		expect(host.textContent).not.toContain(CHOOSE_WORDS);
	});

	it('says it is looking while the wall is still opening', () => {
		const { wall } = empty();

		wall.opening = true;
		flushSync();

		expect(
			host.textContent,
			'a cell mid-opening told somebody to go and pick something'
		).not.toContain(CHOOSE_WORDS);
		expect(host.textContent).toContain('Finding something to play');
	});
});

describe('the mark of a filter waiting for the file to end', () => {
	function waiting() {
		const drawn = show('video');
		drawn.cell.narrowTo(new URLSearchParams({ q: 'holiday' }));
		flushSync();
		const mark = host.querySelector('.waits') as HTMLElement | null;
		if (mark === null) throw new Error('no mark was drawn for a waiting filter');
		return mark;
	}

	it('says what it means when the pointer rests on it', () => {
		const mark = waiting();
		const target = mark.querySelector('.wrap') as HTMLElement;
		target.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		vi.advanceTimersByTime(1000);
		flushSync();

		const said = document.querySelector('[role="tooltip"]');
		expect(said?.textContent ?? '', 'hovering the mark said nothing').toContain(
			'The new filter applies after this file ends'
		);
	});

	it('is a status: nothing in it can be pressed or tabbed to', () => {
		const mark = waiting();
		expect(mark.querySelector('button, a, [tabindex], [role="button"]')).toBeNull();
		expect(mark.getAttribute('tabindex')).toBeNull();
	});
});

describe("the chosen cell's edge", () => {
	it('is a layer inside the stage, lit on the chosen cell only', () => {
		const { wall } = show('video');
		wall.focused = 0;
		flushSync();

		const cell = host.querySelector('section.cell');
		const edge = host.querySelector('.edge [data-target-edge]');
		expect(edge, 'the cell drew no edge').not.toBeNull();
		expect(
			edge?.closest('.stage'),
			'the edge is outside the stage, under the picture'
		).not.toBeNull();
		expect(cell?.classList.contains('chosen')).toBe(true);

		wall.focused = 1;
		flushSync();
		expect(cell?.classList.contains('chosen'), 'a cell that is not chosen is lit').toBe(false);
	});

	it('goes with the chrome, and is drawn for a pointed-at or aimed-at cell too', () => {
		const here = dirname(fileURLToPath(import.meta.url));
		const source = readFileSync(join(here, 'CellMarks.svelte'), 'utf8');
		expect(source).toContain('const edged = $derived(aimed || hovered || (chosen && !quiet));');
	});

	it('stays down while the wall still offers its starts', () => {
		const here = dirname(fileURLToPath(import.meta.url));
		const source = readFileSync(join(here, 'CellView.svelte'), 'utf8');
		expect(source).toContain('chosen={wall.focused === index && !wall.waiting}');
	});

	it("is the shared moving edge, the drop target's, never a line of its own", () => {
		const here = dirname(fileURLToPath(import.meta.url));
		const source = readFileSync(join(here, 'CellMarks.svelte'), 'utf8');
		expect(source).toContain('<TargetEdge radius="stage" wash={aimed} />');
		expect(source, 'the cell drew a dashed line of its own').not.toMatch(/dashed/);
	});
});

describe('a picture that stops arriving', () => {
	// quirk: jsdom's video element always says it is paused
	function playingCell() {
		const shown = show('video');
		shown.wall.paused = false;
		flushSync();
		const video = host.querySelector('video') as HTMLVideoElement;
		Object.defineProperty(video, 'paused', { configurable: true, get: () => false });
		attached.mockClear();
		detach.mockClear();
		return { ...shown, video };
	}

	it('asks for the file again once, then counts it as failed', () => {
		const { cell, video } = playingCell();
		const failed = vi.spyOn(cell, 'failed').mockResolvedValue();
		const reconnecting = vi.spyOn(cell, 'reconnecting').mockResolvedValue();

		video.dispatchEvent(new Event('waiting'));
		vi.advanceTimersByTime(STALL_MS - 1);
		expect(attached, 'the cell acted before the limit').not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(detach, 'the stalled request was not let go').toHaveBeenCalledTimes(1);
		expect(attached, 'the file was not asked for again').toHaveBeenCalledTimes(1);
		expect(reconnecting, 'a file moved meanwhile was not asked about').toHaveBeenCalledTimes(1);
		expect(failed).not.toHaveBeenCalled();

		vi.advanceTimersByTime(STALL_MS);
		expect(failed, 'a file that stalled twice left the cell frozen').toHaveBeenCalledWith(
			STALLED_WORDS
		);
	});

	it('asks again at the size chosen in Quality, not the first one', () => {
		const { cell, video } = playingCell();
		cell.quality = {
			url: '/api/assets/a/small',
			label: '720p',
			detail: null,
			height: 720,
			auto: false,
			smooth: true,
			route: 'transcode'
		};

		video.dispatchEvent(new Event('waiting'));
		vi.advanceTimersByTime(STALL_MS);

		expect(attached).toHaveBeenCalledWith(expect.objectContaining({ url: '/api/assets/a/small' }));
	});

	it('is not a stall when the picture moves', () => {
		const { cell, video } = playingCell();
		const failed = vi.spyOn(cell, 'failed').mockResolvedValue();

		video.dispatchEvent(new Event('waiting'));
		vi.advanceTimersByTime(STALL_MS / 2);
		Object.defineProperty(video, 'currentTime', { configurable: true, get: () => 5 });
		video.dispatchEvent(new Event('timeupdate'));
		vi.advanceTimersByTime(STALL_MS * 2);
		expect(attached, 'a file that recovered on its own was asked for again').not.toHaveBeenCalled();
		expect(failed).not.toHaveBeenCalled();
	});

	it('is not a stall while the wall is held', () => {
		const { wall, cell, video } = playingCell();
		const failed = vi.spyOn(cell, 'failed').mockResolvedValue();

		video.dispatchEvent(new Event('waiting'));
		wall.paused = true;
		flushSync();
		vi.advanceTimersByTime(STALL_MS * 2);
		expect(attached, 'a held cell was treated as stalled').not.toHaveBeenCalled();
		expect(failed).not.toHaveBeenCalled();
	});
});

describe("a cell's sound mark", () => {
	const here = dirname(fileURLToPath(import.meta.url));
	const source = readFileSync(join(here, 'CellMarks.svelte'), 'utf8').replace(/\t/g, '');
	const rule = (selector: string): string => {
		const at = source.indexOf(`${selector} {`);
		expect(at, selector).toBeGreaterThan(-1);
		return source.slice(at, source.indexOf('}', at));
	};

	it("is the key echo's square, in the corner the echo takes", () => {
		const mark = rule('.hearing,\n.waits');
		expect(mark, 'the sound mark is round again').toContain('border-radius: var(--radius-md);');
		expect(mark).toContain('inline-size: var(--space-8);');
		expect(mark).not.toContain('--radius-full');
		const echo = rule('.echo-spot');
		const markTop = /inset-block-start: ([^;]+);/.exec(mark)![1];
		expect(echo, 'the echo sits somewhere other than the sound mark').toContain(
			`inset-block-start: ${markTop};`
		);
	});

	it('puts a cell number beside the square clear of it, never under it', () => {
		const beside = rule('.at.beside');
		const mark = rule('.hearing,\n.waits');
		const markLeft = /inset-inline-start: ([^;]+);/.exec(mark)![1];
		const markSize = /inline-size: ([^;]+);/.exec(mark)![1];
		expect(beside, 'the number sits under the square').toContain(
			`inset-inline-start: calc(${markLeft} + ${markSize} + var(--space-1));`
		);
	});
});
