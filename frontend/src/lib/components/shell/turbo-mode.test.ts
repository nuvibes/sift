/* The leaf and the bolt: what a read of the queue draws and says, and what a press sends. */

import { afterEach, describe, expect, it, vi } from 'vitest';

const sent = vi.hoisted(() => ({
	posts: [] as { path: string; body: unknown }[],
	refuse: false,
	refreshed: 0,
	toasts: [] as string[],
	/* Holds the press's answer back while a test looks at what is drawn meanwhile. */
	gate: null as Promise<void> | null,
	/* A queue read that left before the press, landing during the refresh. */
	stale: null as unknown,
	reading: null as Promise<void> | null,
	/* What the client throws for a refusal, as the mocked module hands it out. */
	Refused: class Refused extends Error {}
}));

vi.mock('$lib/api/client', () => ({
	ApiError: sent.Refused,
	api: {
		post: vi.fn(async (path: string, options?: { body?: unknown }) => {
			if (sent.gate) await sent.gate;
			if (sent.refuse) throw new sent.Refused('refused');
			sent.posts.push({ path, body: options?.body });
			const on = (options?.body as { on: boolean }).on;
			return { stepping_back: !on, turbo_mode: on, pressed: on };
		})
	}
}));

vi.mock('$lib/library/imports.svelte', () => ({
	imports: {
		queue: null,
		look: vi.fn(async function (this: { queue: unknown }) {
			sent.refreshed += 1;
			if (sent.stale !== null) this.queue = sent.stale;
			if (sent.reading) await sent.reading;
		})
	}
}));
/* The app's client mode, as the shell answers it; a browser's answer unless a test says. */
const where = vi.hoisted(() => ({ yes: false }));
vi.mock('./sift-elsewhere.svelte', () => ({ siftElsewhere: where }));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: { show: vi.fn((message: string) => sent.toasts.push(message)) }
}));

import {
	currentTurboMode,
	ecoWhy,
	TURBO_MODE_COPY,
	turboModeSays,
	turboModeState,
	turboModeTip,
	leafDimmed,
	pressTurboMode,
	shareWords,
	usingShare
} from './turbo-mode';
import { imports } from '$lib/library/imports.svelte';

const held = imports as { queue: unknown };

afterEach(() => {
	where.yes = false;
	held.queue = null;
	sent.posts = [];
	sent.refuse = false;
	sent.refreshed = 0;
	sent.toasts = [];
	sent.gate = null;
	sent.stale = null;
	sent.reading = null;
});

const page = (running: number, stepping_back: boolean, turbo_mode: boolean) => ({
	running,
	stepping_back,
	turbo_mode
});

describe('which of the two is drawn', () => {
	it('is the leaf while tasks run on fewer workers because the device is in use', () => {
		expect(turboModeState(page(3, true, false), true)).toBe('less');
	});

	it('is the bolt while every worker runs because somebody pressed for it', () => {
		expect(turboModeState(page(6, false, true), true)).toBe('full');
	});

	it('is nothing while nobody is at the device: the full count by itself', () => {
		expect(turboModeState(page(12, false, false), true)).toBeNull();
	});

	it('is nothing with no tasks running, whichever flag is set', () => {
		expect(turboModeState(page(0, true, false), true)).toBeNull();
		expect(turboModeState(page(0, false, true), true)).toBeNull();
		expect(turboModeState({ stepping_back: true }, true)).toBeNull();
	});

	it('is nothing for a guest, or before the queue has been read', () => {
		expect(turboModeState(page(3, true, false), false)).toBeNull();
		expect(turboModeState(null, true)).toBeNull();
	});

	it('is nothing from a server older than the press, which never says turbo_mode', () => {
		expect(turboModeState({ running: 3, stepping_back: false }, true)).toBeNull();
	});
});

describe('what the tooltip says', () => {
	it('names eco mode, why, the share, and what a press does', () => {
		expect(turboModeTip('less', 25, 'input', [])).toBe(
			"Sift's tasks are using a quarter of this device while you're working. Press to switch to turbo mode, which lets Sift use the whole device."
		);
		held.queue = { running: 6 };
		expect(turboModeTip('full', 25, 'input', [])).toBe(
			"Sift is running 6 tasks and may use all of this device, even though you're working. Press to go back to eco mode, which leaves room for other programs."
		);
	});

	it('says a chosen share in words where it has one and as a percent otherwise', () => {
		expect(usingShare(50)).toBe("Sift's tasks are using half of this device while you're working");
		expect(shareWords(75)).toBe('three quarters');
		expect(shareWords(40)).toBe('40%');
	});

	it('says the default quarter for a server that does not name the share', () => {
		expect(usingShare(undefined)).toBe(
			"Sift's tasks are using a quarter of this device while you're working"
		);
	});

	it('names what other programs keep busy, where the server says', () => {
		expect(ecoWhy('others', ['graphics'])).toBe('other programs are using the GPU');
		expect(ecoWhy('others', ['processor', 'memory'])).toBe(
			'other programs are using the CPU and most of the memory'
		);
		expect(ecoWhy('others', ['processor', 'graphics', 'memory'])).toBe(
			'other programs are using the CPU, the GPU and most of the memory'
		);
		expect(ecoWhy('others', [])).toBe('other programs are busy');
		expect(ecoWhy('others', null)).toBe('other programs are busy');
		expect(ecoWhy('input', ['graphics'])).toBe("you're working");
		held.queue = { running: 1 };
		expect(turboModeSays('full', 25, 'others', ['processor'])).toBe(
			'Sift is running 1 task and may use all of this device, even though other programs are using the CPU'
		);
	});

	it('reads why from the queue page the shell keeps: somebody here, or other programs', () => {
		held.queue = { running: 2, stepping_back: true, step_back_for: 'input' };
		expect(turboModeTip('less')).toBe(
			"Sift's tasks are using a quarter of this device while you're working. Press to switch to turbo mode, which lets Sift use the whole device."
		);
		expect(leafDimmed('less')).toBe(false);
		held.queue = { step_back_share: 50, step_back_for: 'others', step_back_over: ['graphics'] };
		expect(turboModeTip('less')).toBe(
			"Sift's tasks are using half of this device while other programs are using the GPU. Press to switch to turbo mode, which lets Sift use the whole device."
		);
		expect(leafDimmed('less')).toBe(true);
		expect(leafDimmed('full')).toBe(false);
		held.queue = { step_back_for: 'others' };
		expect(turboModeTip('less')).toBe(
			"Sift's tasks are using a quarter of this device while other programs are busy. Press to switch to turbo mode, which lets Sift use the whole device."
		);
		held.queue = null;
		expect(leafDimmed('less')).toBe(false);
		expect(turboModeTip('less')).toBe(
			"Sift's tasks are using a quarter of this device while you're working. Press to switch to turbo mode, which lets Sift use the whole device."
		);
	});
});

describe('a video playing', () => {
	it('is its own cause, said in one wording on the leaf, the bolt, the phone and Activity', () => {
		expect(ecoWhy('playing', ['graphics'])).toBe('a video is playing');
		held.queue = { running: 2, stepping_back: true, step_back_for: 'playing' };
		expect(turboModeTip('less')).toBe(
			"Sift's tasks are using a quarter of this device while a video is playing. Press to switch to turbo mode, which lets Sift use the whole device."
		);
		expect(turboModeSays('full', 25)).toBe(
			'Sift is running 2 tasks and may use all of this device, even though a video is playing'
		);
		expect(leafDimmed('less')).toBe(false);
	});
});

describe("in the app's client mode", () => {
	it('says the state is the device running Sift, never this one', () => {
		where.yes = true;
		held.queue = { running: 2, stepping_back: true, step_back_for: 'input' };
		expect(turboModeTip('less')).toBe(
			"Sift's tasks are using a quarter of the device running Sift while someone's working there. Press to switch to turbo mode, which lets Sift use the whole device."
		);
		expect(turboModeTip('full', 50, 'playing', [])).toBe(
			'Sift is running 2 tasks and may use all of the device running Sift, even though a video is playing. Press to go back to eco mode, which leaves room for other programs.'
		);
		expect(usingShare(25, 'others', ['processor'], true)).toBe(
			"Sift's tasks are using a quarter of the device running Sift while other programs are using the CPU"
		);
	});
});

describe('the press', () => {
	it('sends what was asked for and reads the queue again immediately', async () => {
		await pressTurboMode(true);
		await pressTurboMode(false);
		expect(sent.posts).toEqual([
			{ path: '/jobs/turbo-mode', body: { on: true } },
			{ path: '/jobs/turbo-mode', body: { on: false } }
		]);
		expect(sent.refreshed).toBe(2);
	});

	it("draws the press's own answer immediately, without waiting for the queue's next read", async () => {
		held.queue = { ...page(4, true, false), step_back_for: 'input' };
		await pressTurboMode(true);
		expect(held.queue).toEqual({ ...page(4, false, true), step_back_for: 'input' });
		expect(turboModeState(held.queue as Parameters<typeof turboModeState>[0], true)).toBe('full');
		await pressTurboMode(false);
		expect(turboModeState(held.queue as Parameters<typeof turboModeState>[0], true)).toBe('less');
	});

	it('says so when the server refuses, and leaves the state where the server has it', async () => {
		sent.refuse = true;
		await pressTurboMode(true);
		expect(sent.toasts).toEqual([TURBO_MODE_COPY.failed]);
		expect(sent.refreshed).toBe(0);
	});

	it('draws the bolt on the press, before the server answers', async () => {
		held.queue = { ...page(4, true, false), step_back_for: 'input' };
		let open = () => {};
		sent.gate = new Promise((resolve) => (open = resolve));
		const pressing = pressTurboMode(true);
		expect(currentTurboMode(true)).toBe('full');
		open();
		await pressing;
		expect(currentTurboMode(true)).toBe('full');
	});

	it('puts the leaf back when the server refuses the press', async () => {
		held.queue = { ...page(4, true, false), step_back_for: 'input' };
		let open = () => {};
		sent.gate = new Promise((resolve) => (open = resolve));
		sent.refuse = true;
		const pressing = pressTurboMode(true);
		expect(currentTurboMode(true)).toBe('full');
		open();
		await pressing;
		expect(currentTurboMode(true)).toBe('less');
	});

	it('keeps the bolt over a queue read that left before the press', async () => {
		held.queue = { ...page(4, true, false), step_back_for: 'input' };
		let open = () => {};
		sent.gate = new Promise((resolve) => (open = resolve));
		sent.stale = { ...page(4, true, false), step_back_for: 'input' };
		let read = () => {};
		sent.reading = new Promise((resolve) => (read = resolve));
		const pressing = pressTurboMode(true);
		open();
		await pressing;
		// The stale read has landed inside the refresh; the press stands until the refresh ends.
		expect(held.queue).toEqual(sent.stale);
		expect(currentTurboMode(true)).toBe('full');
		read();
	});
});
