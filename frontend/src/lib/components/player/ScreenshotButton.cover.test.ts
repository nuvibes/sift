/* Screenshot in a drawer: one press where only the frame can be taken, a menu of three in the app. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../../test-setup';
import ScreenshotButton from './ScreenshotButton.svelte';

const mocks = vi.hoisted(() => ({ canCaptureWindow: vi.fn(), takeShot: vi.fn() }));

vi.mock('$lib/bridge', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/bridge')>()),
	bridge: { canCaptureWindow: mocks.canCaptureWindow }
}));
vi.mock('$lib/player/snapshot', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/player/snapshot')>();
	return { ...real, takeShot: mocks.takeShot };
});

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

const video = document.createElement('video');
const stage = document.createElement('div');

function draw(inTheApp: boolean) {
	mocks.canCaptureWindow.mockReturnValue(inTheApp);
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(ScreenshotButton, {
		target: host,
		props: { video, stage, of: 'a1' }
	}) as Record<string, unknown>;
	flushSync();
}

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const door = () => host.querySelector<HTMLButtonElement>('button[aria-label="Screenshot"]');
const rows = () => [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];

it('takes the frame on one press in a browser, of the file on screen', () => {
	draw(false);

	door()?.click();
	flushSync();

	expect(mocks.takeShot.mock.calls).toEqual([['frame', { video, stage, still: null, of: 'a1' }]]);
	expect(document.querySelector('[role="menu"]')).toBeNull();
});

describe('in the app', () => {
	async function opened() {
		draw(true);
		pressWithMouse(door());
		await vi.waitFor(() => {
			flushSync();
			expect(rows()).toHaveLength(3);
		});
	}

	it('asks what to take before taking anything', async () => {
		await opened();

		expect(rows().map(words)).toEqual(['This frame', 'The player', 'The whole window']);
		expect(mocks.takeShot).not.toHaveBeenCalled();
	});

	it.each([
		['This frame', 'frame'],
		['The player', 'player'],
		['The whole window', 'window']
	])('takes what %s names', async (label, shot) => {
		await opened();

		rows()
			.find((one) => words(one) === label)
			?.click();
		flushSync();

		expect(mocks.takeShot.mock.calls).toEqual([[shot, { video, stage, still: null, of: 'a1' }]]);
	});
});
