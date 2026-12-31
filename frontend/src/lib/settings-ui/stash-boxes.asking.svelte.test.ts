// SPDX-License-Identifier: AGPL-3.0-or-later
/* The stash-box store's writes and questions: what each sends, and what a failure says. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { settingChanges } from '$lib/library/changes.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { StashBoxes } from './stash-boxes.svelte';

const BOX = { id: 'b1', name: 'StashDB', enabled: true };

beforeEach(() => {
	vi.spyOn(api, 'get').mockResolvedValue({ boxes: [BOX], answers: [{ box: 'StashDB' }] } as never);
	for (const verb of ['post', 'put', 'del'] as const) {
		vi.spyOn(api, verb).mockResolvedValue(undefined as never);
	}
});

afterEach(() => {
	vi.restoreAllMocks();
});

const listReads = () =>
	vi.mocked(api.get).mock.calls.filter(([path]) => path === '/stash-boxes').length;

describe('changing a box', () => {
	it('sends one thing at a time and reads the list again after each', async () => {
		const boxes = new StashBoxes();
		const added = { name: 'StashDB', endpoint: 'https://box.test/graphql', api_key: null };

		expect(await boxes.add(added)).toBeUndefined();
		await boxes.setEnabled('b1', false);
		await boxes.setPace('b1', 60);
		await boxes.setRoute('b1', 'direct');
		await boxes.forget('b1');

		expect(api.post).toHaveBeenCalledWith('/stash-boxes', { body: added });
		expect(vi.mocked(api.put).mock.calls).toEqual([
			['/stash-boxes/b1', { body: { enabled: false } }],
			['/stash-boxes/b1', { body: { requests_per_minute: 60 } }],
			['/stash-boxes/b1', { body: { route: 'direct' } }]
		]);
		expect(api.del).toHaveBeenCalledWith('/stash-boxes/b1');
		expect(listReads()).toBe(5);
		expect(boxes.busy).toBe(false);
		expect(boxes.items).toEqual([BOX]);
	});

	it('throws away what a box has said without reading the list again', async () => {
		const boxes = new StashBoxes();
		expect(await boxes.forgetAnswers('b1')).toBeUndefined();
		expect(api.del).toHaveBeenCalledWith('/stash-boxes/b1/answers');
		expect(listReads()).toBe(0);
	});

	it('answers every refusal as a sentence, and leaves the control usable', async () => {
		const refusal = new ApiError(400, 'no', 'That address is not a stash-box');
		for (const verb of ['post', 'put', 'del'] as const) {
			vi.mocked(api[verb]).mockRejectedValue(refusal);
		}
		const boxes = new StashBoxes();

		const answers = [
			await boxes.add({ name: 'x', endpoint: 'x', api_key: null }),
			await boxes.setEnabled('b1', true),
			await boxes.replaceKey('b1', 'k'),
			await boxes.forget('b1'),
			await boxes.forgetAnswers('b1'),
			await boxes.check('b1')
		];

		expect(answers).toEqual(Array(6).fill('That address is not a stash-box'));
		expect(boxes.busy).toBe(false);
		expect(listReads()).toBe(0);
	});
});

describe('asking a box', () => {
	it('answers a check with nothing, the problem, or that it did not answer', async () => {
		const boxes = new StashBoxes();
		vi.mocked(api.post).mockResolvedValueOnce({ ok: true } as never);
		expect(await boxes.check('b1')).toBeUndefined();
		vi.mocked(api.post).mockResolvedValueOnce({ ok: false, problem: 'The key is wrong' } as never);
		expect(await boxes.check('b1')).toBe('The key is wrong');
		vi.mocked(api.post).mockResolvedValueOnce({ ok: false, problem: null } as never);
		expect(await boxes.check('b1')).toBe("The stash-box didn't respond.");
	});

	it('recognises one file by its id', async () => {
		expect(await new StashBoxes().recognise('f1')).toEqual([{ box: 'StashDB' }]);
		expect(api.get).toHaveBeenCalledWith('/stash-boxes/recognise/f1');
	});
});

it('empties the list and says why when it cannot be read, and reads it again on a change', async () => {
	const boxes = new StashBoxes();
	await boxes.load();
	vi.mocked(api.get).mockRejectedValueOnce(new TypeError('dropped'));
	await boxes.load();
	expect(boxes.items).toEqual([]);
	expect(boxes.problem).toBe(UNREACHABLE);

	const stop = $effect.root(() => boxes.follow());
	flushSync();
	settingChanges.changed();
	flushSync();
	await vi.waitFor(() => expect(boxes.items).toEqual([BOX]));
	expect(boxes.problem).toBeNull();
	stop();
});
