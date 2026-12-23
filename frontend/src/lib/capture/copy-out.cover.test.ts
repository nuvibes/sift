/* A file saved from its own menu that could not be had: what is said, and what can be done. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { vaultPrompt } from '$lib/shell/vault.svelte';
import { copyOut, type Copyable } from './copy-out';

const mocks = vi.hoisted(() => ({
	ask: vi.fn(),
	copyPicture: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	fetchInSession: mocks.ask
}));
vi.mock('$lib/shell/clipboard', () => ({
	canCopyPicture: () => true,
	copyPicture: mocks.copyPicture
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const VIDEO: Copyable = { id: 'a1', kind: 'video', src: '/out/a1', filename: 'quillmoss.mp4' };
const STILL: Copyable = { id: 'a2', kind: 'image', src: '/out/a2', filename: 'quillmoss.png' };

/** The names of the files this page handed the browser to save. */
let saved: string[];

beforeEach(() => {
	saved = [];
	vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
		this: HTMLAnchorElement
	) {
		saved.push(this.download);
	});
});

afterEach(() => {
	vi.restoreAllMocks();
	vi.resetAllMocks();
});

const said = () => mocks.show.mock.calls.map(([words]) => wordsOf(words));
const answer = (status: number, body = '') => new Response(body, { status });

describe('a file that cannot be downloaded', () => {
	it.each([404, 410])('is said to be gone from its folder on a %i', async (status) => {
		mocks.ask.mockResolvedValue(answer(status));

		await copyOut(VIDEO);

		expect(mocks.ask.mock.calls).toEqual([['/out/a1', { method: 'HEAD' }]]);
		expect(said()).toEqual([
			"Sift couldn't get quillmoss.mp4. The file isn't in its folder any more."
		]);
		expect(saved).toEqual([]);
	});

	it('is said to be in the vault, with a press that asks for the way in', async () => {
		const ask = vi.spyOn(vaultPrompt, 'ask').mockImplementation(() => {});
		mocks.ask.mockResolvedValue(answer(423));

		await copyOut(VIDEO);

		expect(said()).toEqual([
			"Sift couldn't get quillmoss.mp4. The file is in your vault. Unlock the vault to save it."
		]);
		const { action } = mocks.show.mock.calls[0][1];
		expect(action.label).toBe('Unlock');
		expect(ask).not.toHaveBeenCalled();
		action.run();
		expect(ask).toHaveBeenCalledTimes(1);
		expect(saved).toEqual([]);
	});
});

describe('a still that could not be copied', () => {
	it('is downloaded, and said to be, when the picture could not be fetched to copy', async () => {
		mocks.ask.mockRejectedValue(new TypeError('Failed to fetch'));

		await copyOut(STILL);

		expect(saved).toEqual(['quillmoss.png']);
		expect(said()).toEqual([
			"Sift couldn't copy the image, so Sift downloaded the image instead. Find it in your downloads folder."
		]);
		expect(mocks.copyPicture).not.toHaveBeenCalled();
	});

	it('is not downloaded either where the file has gone', async () => {
		mocks.ask.mockImplementation(async () => answer(404));

		await copyOut(STILL);

		expect(saved).toEqual([]);
		expect(said()).toEqual([
			"Sift couldn't get quillmoss.png. The file isn't in its folder any more."
		]);
	});
});

describe('a still somebody may not save', () => {
	it.each([
		['{"detail":"saving files is off for guests."}', 'Saving files is off for guests.'],
		['<html>', "You don't have permission to save this file."],
		['{"detail":"  "}', "You don't have permission to save this file."]
	])('is refused once, for the answer %s, and not downloaded instead', async (body, words) => {
		mocks.ask.mockResolvedValue(answer(403, body));

		await copyOut(STILL);

		expect(mocks.ask).toHaveBeenCalledTimes(1);
		expect(said()).toEqual([words]);
		expect(saved).toEqual([]);
	});
});
