// SPDX-License-Identifier: AGPL-3.0-or-later
/* Keeping the last seconds as a clip, a frame out of a video or a picture, and what is said while
 * a saved screenshot is on its way into the library. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	show: vi.fn(),
	request: vi.fn(),
	clip: vi.fn(),
	copy: vi.fn(async (_picture: Blob) => true),
	values: new Map<string, unknown>()
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/edit/edit.svelte', () => ({ clipTheStretch: mocks.clip }));
vi.mock('$lib/shell/clipboard', () => ({ copyPicture: mocks.copy }));
vi.mock('$lib/capture/copy-out', () => ({ triggerDownload: vi.fn() }));
vi.mock('$lib/capture/shutter', () => ({ shutter: vi.fn() }));
vi.mock('$lib/settings-ui/settings', () => ({
	fetchSettingValues: async () => mocks.values,
	onSettingsSaved: () => {}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/api/client', () => ({
	request: mocks.request,
	ApiError: class extends Error {
		detail?: string;
	}
}));

import { wordsOf } from '$lib/components/common/toast-pieces';
import { drawnBox, deliver, keepTheLast, takeShot } from './snapshot';

const PICTURE = new Blob(['x'], { type: 'image/png' });

function sized<T extends HTMLElement>(element: T, sizes: Record<string, number>): T {
	for (const [name, value] of Object.entries(sizes))
		Object.defineProperty(element, name, { value });
	return element;
}

beforeEach(() => {
	vi.useFakeTimers();
	mocks.show.mockReset();
	mocks.request.mockReset();
	mocks.clip.mockReset();
	mocks.copy.mockClear();
	mocks.values = new Map();
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
});

describe('keeping the last seconds', () => {
	it('asks for what is behind the playhead, and says it is being saved', async () => {
		mocks.clip.mockResolvedValue({ made: true });
		await keepTheLast('f1', 42.5, 10);
		expect(mocks.clip).toHaveBeenCalledWith('f1', 32_500, 10_000);
		expect(mocks.show).toHaveBeenCalledWith('Saving the last 10 seconds as a new file', {
			tone: 'success'
		});
	});

	it('says why it was refused, and asks nothing before anything has played', async () => {
		mocks.clip.mockResolvedValue({
			made: false,
			because: "There's nothing between the start and the end to save."
		});
		await keepTheLast('f1', 42.5, 10);
		expect(mocks.show).toHaveBeenLastCalledWith(
			"There's nothing between the start and the end to save.",
			{ tone: 'error' }
		);

		await keepTheLast('f1', 0, 10);
		expect(mocks.clip).toHaveBeenCalledTimes(1);
		expect(mocks.show).toHaveBeenLastCalledWith(
			"Nothing has played yet, so there's nothing to clip",
			{
				tone: 'error'
			}
		);
	});
});

describe('a frame', () => {
	const drawn = vi.fn();

	beforeEach(() => {
		drawn.mockReset();
		vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
			drawImage: drawn
		} as never);
		vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(function (
			this: HTMLCanvasElement,
			take: BlobCallback
		) {
			take(new Blob([`${this.width}x${this.height}`], { type: 'image/png' }));
		});
	});

	const copied = async () => await mocks.copy.mock.calls[0][0].text();

	it('is the whole picture at its own size, from a video, a still or a canvas', async () => {
		const video = sized(document.createElement('video'), { videoWidth: 1920, videoHeight: 1080 });
		await takeShot('frame', { video, stage: null });
		expect(drawn).toHaveBeenCalledWith(video, 0, 0);
		expect(await copied()).toBe('1920x1080');

		mocks.copy.mockClear();
		const still = sized(new Image(), { naturalWidth: 640, naturalHeight: 480 });
		await takeShot('frame', { video: null, stage: null, still });
		expect(await copied()).toBe('640x480');

		mocks.copy.mockClear();
		const canvas = document.createElement('canvas');
		canvas.width = 32;
		canvas.height = 16;
		await takeShot('frame', { video: null, stage: null, still: canvas });
		expect(await copied()).toBe('32x16');
	});

	it('is refused in words where there is no picture yet, or the browser will not give it', async () => {
		await takeShot('frame', { video: null, stage: null });
		await takeShot('frame', { video: document.createElement('video'), stage: null });
		vi.mocked(HTMLCanvasElement.prototype.toBlob).mockImplementation(() => {
			throw new DOMException('tainted', 'SecurityError');
		});
		await takeShot('frame', {
			video: sized(document.createElement('video'), { videoWidth: 4, videoHeight: 4 }),
			stage: null
		});
		vi.mocked(HTMLCanvasElement.prototype.getContext).mockReturnValue(null);
		await takeShot('frame', {
			video: sized(document.createElement('video'), { videoWidth: 4, videoHeight: 4 }),
			stage: null
		});

		expect(mocks.show.mock.calls).toEqual(
			Array(4).fill(["The screenshot couldn't be taken", { tone: 'error' }])
		);
		expect(mocks.copy).not.toHaveBeenCalled();
	});

	it('fills its own box where the picture is not fitted inside one', () => {
		const still = sized(new Image(), { naturalWidth: 640, naturalHeight: 480 });
		still.getBoundingClientRect = () => ({ left: 5, top: 6, width: 70, height: 80 }) as DOMRect;
		expect(drawnBox(still)).toEqual({ left: 5, top: 6, width: 70, height: 80 });
		vi.spyOn(window, 'getComputedStyle').mockReturnValue({ objectFit: 'contain' } as never);
		expect(drawnBox(still)).toEqual({ left: 5, top: 19.75, width: 70, height: 52.5 });
	});
});

describe('a screenshot on its way into the library', () => {
	/* What the import's rows say, one answer per time it is asked about. */
	let rows: object[];

	beforeEach(() => {
		mocks.values = new Map([['playback.screenshot', 'save']]);
		rows = [];
		mocks.request.mockImplementation(async (_verb: string, path: string) => {
			if (path === '/capture/import/file') return { job_id: 'j1' };
			if (path.endsWith('/steps')) return { jobs: [] };
			return { jobs: [{ id: 'j1', state: 'running', ...(rows.shift() ?? {}) }] };
		});
	});

	const said = () => mocks.show.mock.calls.map(([words]) => wordsOf(words));

	it('says why the import failed, in its own words where it has any', async () => {
		rows = [{}, { state: 'failed', error: 'The disk is full' }];
		await deliver(PICTURE, 'a.png');
		expect(said()).toEqual([]);
		await vi.advanceTimersByTimeAsync(250);
		expect(said()).toEqual(['The disk is full']);

		rows = [{ state: 'canceled', error: null }];
		await deliver(PICTURE, 'a.png');
		await vi.advanceTimersByTimeAsync(0);
		expect(said()[1]).toBe("The screenshot couldn't be saved");
	});

	it('says what the import noted when it took no new file', async () => {
		rows = [{ state: 'done', note: 'That picture is already in the library' }];
		await deliver(PICTURE, 'a.png');
		await vi.advanceTimersByTimeAsync(0);
		expect(said()).toEqual(['That picture is already in the library']);
	});

	it('asks again after a dropped read, and says it is saved once it has waited long enough', async () => {
		await deliver(PICTURE, 'a.png');
		mocks.request.mockRejectedValue(new TypeError('dropped'));
		await vi.advanceTimersByTimeAsync(29_000);
		expect(said()).toEqual([]);
		await vi.advanceTimersByTimeAsync(2000);
		expect(said()).toEqual(['Screenshot saved to your library']);
	});

	it('keeps the name it was sent under where the new file cannot be read', async () => {
		mocks.request.mockImplementation(async (_verb: string, path: string) => {
			if (path === '/capture/import/file') return { job_id: 'j1' };
			if (path.endsWith('/steps')) return { jobs: [{ subject_id: 'f9' }] };
			throw new Error('no');
		});
		await deliver(PICTURE, 'a.png');
		await vi.advanceTimersByTimeAsync(0);
		expect(said()).toEqual(['Screenshot saved to your library as a.png']);
	});
});
