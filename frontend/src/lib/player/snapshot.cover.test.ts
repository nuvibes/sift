// SPDX-License-Identifier: AGPL-3.0-or-later
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	show: vi.fn(),
	request: vi.fn(),
	settings: vi.fn(),
	copy: vi.fn()
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/clipboard', () => ({ copyPicture: mocks.copy }));
vi.mock('$lib/capture/copy-out', () => ({ triggerDownload: vi.fn() }));
vi.mock('$lib/capture/shutter', () => ({ shutter: vi.fn() }));
vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: mocks.settings,
	onSettingsSaved: () => {}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: {
		get: (path: string, options?: object) => mocks.request('GET', path, options),
		post: (path: string, options?: object) => mocks.request('POST', path, options)
	}
}));

import { ApiError } from '$lib/api/client';
import { deliver, takeShot } from './snapshot';

const PICTURE = new Blob(['x'], { type: 'image/png' });

beforeEach(() => {
	vi.clearAllMocks();
	mocks.copy.mockResolvedValue(true);
	mocks.settings.mockResolvedValue(new Map([['playback.screenshot', 'save']]));
});

describe('a screenshot', () => {
	it('is copied where the setting cannot be read, since copying is the default', async () => {
		mocks.settings.mockRejectedValue(new Error('no'));
		await deliver(PICTURE, 'screenshot-a.png');
		expect(mocks.copy).toHaveBeenCalledWith(PICTURE);
		expect(mocks.request).not.toHaveBeenCalled();
		expect(mocks.show).toHaveBeenCalledWith('Screenshot copied', { tone: 'success' });
	});

	it('goes to the clipboard when the press says so, whatever a screenshot is set to', async () => {
		await deliver(PICTURE, 'frame-0m05s.png', 'a1', true);
		expect(mocks.copy).toHaveBeenCalledWith(PICTURE);
		expect(mocks.request).not.toHaveBeenCalled();
		expect(mocks.show).toHaveBeenCalledWith('Screenshot copied', { tone: 'success' });
	});

	it('the library refuses says why, and is not copied instead', async () => {
		mocks.request.mockRejectedValueOnce(new ApiError(507, 'Full', 'The disk is full.'));
		await deliver(PICTURE, 'screenshot-a.png');
		mocks.request.mockRejectedValueOnce(new Error('dropped'));
		await deliver(PICTURE, 'screenshot-a.png');
		expect(mocks.show.mock.calls).toEqual([
			['The disk is full.', { tone: 'error', failure: expect.anything() }],
			["Sift couldn't save the screenshot", { tone: 'error', failure: expect.anything() }]
		]);
		expect(mocks.copy).not.toHaveBeenCalled();
	});
});

describe('a picture of the window', () => {
	const captureWindow = vi.fn(async () => new Uint8Array([1]));
	let running: object[];

	beforeEach(() => {
		vi.useFakeTimers();
		window.sift = { captureWindow };
		Object.defineProperty(document, 'getAnimations', {
			configurable: true,
			value: () => running
		});
	});

	afterEach(() => {
		vi.useRealTimers();
		delete window.sift;
		Reflect.deleteProperty(document, 'getAnimations');
	});

	const animation = (endTime: number, finished: Promise<unknown>) => ({
		effect: { getComputedTiming: () => ({ endTime }) },
		finished
	});
	const never = new Promise(() => {});

	it('waits for a menu still leaving, and is taken once it has gone', async () => {
		let gone = () => {};
		running = [animation(200, new Promise<void>((settle) => (gone = settle)))];
		const taken = takeShot('window', { video: null, stage: null });
		await vi.advanceTimersByTimeAsync(300);
		expect(captureWindow).not.toHaveBeenCalled();
		gone();
		await vi.advanceTimersByTimeAsync(100);
		expect(captureWindow).toHaveBeenCalledWith(null);
		await taken;
	});

	it('does not wait for an animation that never ends', async () => {
		running = [animation(Infinity, never)];
		const taken = takeShot('window', { video: null, stage: null });
		await vi.advanceTimersByTimeAsync(300);
		expect(captureWindow).toHaveBeenCalledTimes(1);
		await taken;
	});
});
