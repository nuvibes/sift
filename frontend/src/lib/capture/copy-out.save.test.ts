/* Saving files to this device, one or a whole selection, and the words for what did not go; and the
 * progress a desktop drag shows while the file is fetched. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { dragOut, saveActionIcon, saveEach, saveToDevice } from './copy-out';
import { toasts } from '$lib/shell/toasts.svelte';
import { vaultPrompt } from '$lib/shell/vault.svelte';
import type { DragProgress } from '$lib/bridge';

const held = vi.hoisted(() => ({ canSave: true }));
vi.mock('$lib/shell/session.svelte', () => ({ session: held }));

/** Each file's answer to the HEAD asked before it is claimed, by asset id. */
function heads(statuses: Record<string, number>) {
	const asked = vi.fn(async (url: URL | RequestInfo) => {
		const id = /assets\/([^/]+)\//.exec(String(url))?.[1] ?? '';
		return new Response(null, { status: statuses[id] ?? 200 });
	});
	vi.stubGlobal('fetch', asked);
	return asked;
}

const file = (id: string) => ({ id, original_filename: `${id}.mp4` });

/** Every toast, as words, with the link pieces read as their text. */
function said(): string[] {
	return vi
		.mocked(toasts.show)
		.mock.calls.map(([message]) =>
			typeof message === 'string'
				? message
				: (message as (string | { text: string })[])
						.map((part) => (typeof part === 'string' ? part : part.text))
						.join('')
		);
}

let clicks: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
	vi.spyOn(toasts, 'show').mockImplementation(() => 7 as never);
	clicks = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
});

afterEach(() => {
	held.canSave = true;
	delete window.sift;
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
});

describe('saving a whole selection', () => {
	it('downloads every file there is and says how many', async () => {
		heads({});

		await saveEach([file('a1'), file('a2'), file('a3')]);

		expect(clicks).toHaveBeenCalledTimes(3);
		expect(said()).toEqual(['Downloading 3 files. Find them in your downloads.']);
	});

	it('says the one file was downloaded', async () => {
		heads({});

		await saveEach([file('a1')]);

		expect(said()).toEqual([
			'Downloaded. The file is in your downloads folder, ready to drag anywhere.'
		]);
	});

	it('says how many went when some files are gone', async () => {
		heads({ a2: 404, a3: 410 });

		await saveEach([file('a1'), file('a2'), file('a3')]);

		expect(clicks).toHaveBeenCalledTimes(1);
		expect(said()).toEqual([
			"1 of 3 files downloaded. Sift couldn't get a2.mp4 and a3.mp4. They aren't in their folders any more."
		]);
	});

	it('names the one file that is gone when nothing went', async () => {
		heads({ a1: 404 });

		await saveEach([file('a1')]);

		expect(clicks).not.toHaveBeenCalled();
		expect(said()).toEqual(["Sift couldn't get a1.mp4. The file isn't in its folder any more."]);
	});

	it('links the first of several gone files and opens onto the others', async () => {
		heads({ a1: 404, a2: 404, a3: 404, a4: 404 });

		await saveEach([file('a1'), file('a2'), file('a3'), file('a4')]);

		const pieces = vi.mocked(toasts.show).mock.calls[0][0] as { text: string }[];
		expect(pieces).toContainEqual({ text: 'a1.mp4', kind: 'asset', id: 'a1' });
		const rest = pieces.find((one) => typeof one !== 'string' && 'rest' in one);
		expect(rest).toMatchObject({ text: '3 more' });
		expect(JSON.stringify(rest)).toContain('a4.mp4');
	});

	it('puts the vault first, with the way to unlock it', async () => {
		heads({ a1: 423, a2: 423, a3: 404 });
		const ask = vi.spyOn(vaultPrompt, 'ask').mockImplementation(() => {});

		await saveEach([file('a1'), file('a2'), file('a3'), file('a4')]);

		expect(said()).toEqual([
			'1 of 4 files downloaded. 2 files are in your vault. Unlock the vault to save them.'
		]);
		const options = vi.mocked(toasts.show).mock.calls[0][1] as {
			action: { label: string; run: () => void };
		};
		expect(options.action.label).toBe('Unlock');
		options.action.run();
		expect(ask).toHaveBeenCalled();
	});

	it('says the one file in the vault', async () => {
		heads({ a1: 423 });

		await saveEach([file('a1')]);

		expect(said()).toEqual(['One file is in your vault. Unlock the vault to save it.']);
	});

	it('says a location could not be taken out of the files, one or several', async () => {
		heads({ a1: 422 });
		await saveEach([file('a1')]);
		heads({ a1: 422, a2: 422 });
		await saveEach([file('a1'), file('a2')]);

		expect(said()).toEqual([
			"Sift couldn't remove the GPS location from a1.mp4, so the file wasn't saved.",
			"Sift couldn't remove the GPS location from a1.mp4 and a2.mp4, so they weren't saved."
		]);
	});

	it('names a file by its id when it has no imported name', async () => {
		heads({ a1: 404 });

		await saveEach([{ id: 'a1', original_filename: null }]);

		expect(said()).toEqual(["Sift couldn't get a1. The file isn't in its folder any more."]);
	});

	it('downloads when the question itself could not be asked', async () => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => {
				throw new TypeError('Failed to fetch');
			})
		);

		await saveEach([file('a1')]);

		expect(clicks).toHaveBeenCalledTimes(1);
	});
});

describe('saving one file to this device', () => {
	const one = { id: 'a1', media_type: 'image', original_filename: 'still.png' };

	it('downloads it and says it was saved, never copying a still', async () => {
		const asked = heads({});

		await saveToDevice(one);

		expect(String(asked.mock.calls[0][0])).toContain('/api/assets/a1/save-to-device');
		expect(clicks).toHaveBeenCalledTimes(1);
		expect(said()).toEqual(['Saved still.png']);
	});

	it('says it is in the vault, with the way to unlock it', async () => {
		heads({ a1: 423 });

		await saveToDevice(one);

		expect(clicks).not.toHaveBeenCalled();
		expect(said()).toEqual([
			"Sift couldn't get still.png. The file is in your vault. Unlock the vault to save it."
		]);
	});

	it('says a location could not be taken out of it', async () => {
		heads({ a1: 422 });

		await saveToDevice(one);

		expect(said()).toEqual([
			"Sift couldn't remove the GPS location from still.png, so the file wasn't saved."
		]);
	});
});

describe('the glyph on a save row', () => {
	it('is a download for a selection and for anything but a still', () => {
		expect(saveActionIcon('image', 3)).toBe('download');
		expect(saveActionIcon('video')).toBe('download');
		expect(saveActionIcon('gif')).toBe('download');
	});
});

describe('a desktop drag fetching its file first', () => {
	function event(): DragEvent {
		return { preventDefault: vi.fn() } as unknown as DragEvent;
	}

	it('shows a bar from the first report and moves it on the next, for its own file only', async () => {
		let report: (progress: DragProgress) => void = () => {};
		let finish: (outcome: string) => void = () => {};
		const stop = vi.fn();
		window.sift = {
			startDrag: () => new Promise<string>((done) => (finish = done)),
			onDragProgress: (listen: (progress: DragProgress) => void) => {
				report = listen;
				return stop;
			}
		};
		const advance = vi.spyOn(toasts, 'advance').mockImplementation(() => {});

		dragOut(event(), { id: 'a1', filename: 'clip.mp4' });
		report({ assetId: 'other', received: 1, total: 10 } as DragProgress);
		report({ assetId: 'a1', received: 1, total: null } as DragProgress);
		report({ assetId: 'a1', received: 5, total: 10 } as DragProgress);
		finish('dragged');

		await vi.waitFor(() => expect(stop).toHaveBeenCalled());
		expect(said()).toEqual(['Getting clip.mp4 ready to drag\u2026']);
		expect(vi.mocked(toasts.show).mock.calls[0][1]).toEqual({ progress: { value: null, max: 0 } });
		expect(advance).toHaveBeenCalledWith(7, { value: 5, max: 10 });
	});

	it('settles the bar into the failure when the drag did not go', async () => {
		let report: (progress: DragProgress) => void = () => {};
		window.sift = {
			startDrag: async () => {
				report({ assetId: 'a1', received: 1, total: 10 } as DragProgress);
				return 'unavailable';
			},
			onDragProgress: (listen: (progress: DragProgress) => void) => {
				report = listen;
				return () => {};
			}
		};
		heads({});
		const settle = vi.spyOn(toasts, 'settle').mockImplementation(() => {});

		dragOut(event(), { id: 'a1', filename: 'clip.mp4' });

		await vi.waitFor(() => expect(settle).toHaveBeenCalled());
		const [id, words, tone] = settle.mock.calls[0];
		expect(id).toBe(7);
		expect(
			(words as (string | { text: string })[])
				.map((p) => (typeof p === 'string' ? p : p.text))
				.join('')
		).toBe("Sift couldn't get clip.mp4");
		expect(tone).toBe('error');
	});

	it('takes the bar down and says the vault when the file is in it', async () => {
		let report: (progress: DragProgress) => void = () => {};
		window.sift = {
			startDrag: async () => {
				report({ assetId: 'a1', received: 1, total: 10 } as DragProgress);
				return 'unavailable';
			},
			onDragProgress: (listen: (progress: DragProgress) => void) => {
				report = listen;
				return () => {};
			}
		};
		vi.stubGlobal(
			'fetch',
			vi.fn(
				async (url: URL | RequestInfo) =>
					new Response(null, { status: String(url).includes('save-to-device') ? 423 : 200 })
			)
		);
		const dismiss = vi.spyOn(toasts, 'dismiss').mockImplementation(() => {});

		dragOut(event(), { id: 'a1', filename: 'clip.mp4' });

		await vi.waitFor(() => expect(dismiss).toHaveBeenCalledWith(7));
		expect(said().at(-1)).toBe(
			"Sift couldn't get clip.mp4. The file is in your vault. Unlock the vault to save it."
		);
	});
});
