// SPDX-License-Identifier: AGPL-3.0-or-later
/* A cross under a file that the server refuses: the row comes back in its place and the reason is
 * said once. And nothing the last file belonged to is left under the next picture. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { FileBand } from './file-band.svelte';

const two = (id: string, name: string) => [
	{ id, name },
	{ id: `${id}-2`, name: `${name} two` }
];

const REFUSED = {
	changed: 0,
	skipped: 1,
	reason: 'It is in your vault.',
	reason_many: 'They are in your vault.',
	vault_locked: true,
	decision_ids: [],
	faces: 0
};

beforeEach(() => {
	vi.spyOn(api, 'get').mockImplementation((async (path: string) => {
		if (path.endsWith('/tags')) return two('t1', 'beach');
		if (path.endsWith('/people')) return two('p1', 'Ada Byron');
		if (path === '/collections') return { items: two('c1', 'Summer') };
		if (path === '/photo-sets') return { items: two('h1', 'Pier') };
		if (path === '/songs') return { items: [{ id: 'g1', name: 'Harbor lights' }] };
		return [];
	}) as never);
	vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
});

afterEach(() => {
	vi.restoreAllMocks();
});

const all = (band: FileBand) =>
	[band.people, band.tags, band.heldBy, band.shotIn, band.setTo].map((rows) =>
		rows.map((one) => one.id)
	);

const EVERYTHING = [['p1', 'p1-2'], ['t1', 't1-2'], ['c1', 'c1-2'], ['h1', 'h1-2'], ['g1']];

const CROSSES: [string, (band: FileBand) => Promise<void>][] = [
	['a person', (band) => band.detach({ id: 'p1', name: 'Ada Byron' })],
	['a tag', (band) => band.untag('t1')],
	['a collection', (band) => band.leave(band.heldBy[0])],
	['a photo set', (band) => band.leave(band.shotIn[0])],
	['a song', (band) => band.leave(band.setTo[0])]
];

describe.each(CROSSES)('a refused cross on %s', (_name, press) => {
	it('puts the row back where it stood, and says why with the way through', async () => {
		vi.spyOn(api, 'post').mockResolvedValue(REFUSED as never);
		const band = new FileBand(() => 'f1');
		await band.load('f1');
		await press(band);
		expect(all(band)).toEqual(EVERYTHING);
		expect(toasts.show).toHaveBeenCalledTimes(1);
		expect(toasts.show).toHaveBeenCalledWith(
			"One file couldn't be included. It is in your vault.",
			expect.objectContaining({ tone: 'error', icon: 'lock' })
		);
	});

	it('does the same when the request never landed', async () => {
		vi.spyOn(api, 'post').mockRejectedValue(new Error('no'));
		const band = new FileBand(() => 'f1');
		await band.load('f1');
		await press(band);
		expect(all(band)).toEqual(EVERYTHING);
		expect(toasts.show).toHaveBeenCalledTimes(1);
	});
});

it('leaves a second row off when only the first was refused', async () => {
	let refuse!: (answer: unknown) => void;
	vi.spyOn(api, 'post')
		.mockReturnValueOnce(new Promise((land: (answer: unknown) => void) => (refuse = land)) as never)
		.mockResolvedValue({ ...REFUSED, changed: 1, skipped: 0 } as never);
	const band = new FileBand(() => 'f1');
	await band.load('f1');
	const first = band.untag('t1');
	await band.untag('t1-2');
	refuse(REFUSED);
	await first;
	expect(band.tags.map((one) => one.id)).toEqual(['t1']);
});

describe('the next file', () => {
	it('is drawn with no collection, photo set or song of the last one', async () => {
		let now = 'f1';
		const band = new FileBand(() => now);
		await band.load('f1');
		now = 'f2';
		band.step();
		band.stop();
		expect(all(band)).toEqual([[], [], [], [], []]);
	});

	it("reads its own lists while the last one's cross is still out, and is not given its row", async () => {
		let refuse!: (answer: unknown) => void;
		vi.spyOn(api, 'post').mockReturnValue(
			new Promise((land: (answer: unknown) => void) => (refuse = land)) as never
		);
		let now = 'f1';
		const band = new FileBand(() => now);
		await band.load('f1');
		const pressed = band.untag('t1');
		now = 'f2';
		let answer!: () => void;
		const slow = new Promise<void>((yes) => (answer = yes));
		vi.mocked(api.get).mockImplementation((async (path: string) => {
			await slow;
			return path.endsWith('/tags') ? [{ id: 't9', name: 'dusk' }] : { items: [] };
		}) as never);
		band.step();
		band.stop();
		const reading = band.load('f2');
		refuse(REFUSED);
		await pressed;
		expect(band.tags).toEqual([]);
		answer();
		await reading;
		expect(band.tags.map((one) => one.id)).toEqual(['t9']);
		expect(band.bandFor).toBe('f2');
	});
});
