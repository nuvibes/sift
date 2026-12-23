/* What the song lookup says when the server refuses it or cannot be reached. */

import { expect, it, vi } from 'vitest';

import { ApiError } from '$lib/api/client';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { MusicLookup, type LookupWire } from './music-lookup.svelte';

type State = Awaited<ReturnType<LookupWire['read']>>;

function state(over: Partial<State> = {}): State {
	return {
		on: true,
		route: null,
		key_set: true,
		key_ready: true,
		label: 'AcoustID',
		source: 'acoustid',
		ask_again: 0,
		ask_again_after_days: 30,
		not_known: 0,
		owed: 0,
		ready: true,
		...over
	};
}

function wire(over: Partial<LookupWire> = {}): LookupWire {
	return {
		read: async () => state(),
		declared: async () => [],
		save: async () => {},
		setKey: async () => state(),
		deleteKey: async () => state({ key_set: false }),
		test: async () => ({ ok: true, said: 'worked' }),
		askAgain: async () => ({ job_id: null, left_out: 0, pieces: [], queued: 0, said: 'asked' }),
		...over
	};
}

const refused = (detail?: string) => new ApiError(400, 'Bad Request', detail);

it('says it could not load, and stops saying so once a read answers', async () => {
	const read = vi.fn<LookupWire['read']>().mockRejectedValueOnce(new Error('offline'));
	const lookup = new MusicLookup(wire({ read }));

	await lookup.load();
	expect(lookup.failed).toBe(true);
	expect(lookup.state).toBeNull();

	read.mockResolvedValueOnce(state({ owed: 4 }));
	await lookup.load();
	expect(lookup.failed).toBe(false);
	expect(lookup.state?.owed).toBe(4);
});

it('ignores a read that fails after a newer one has answered', async () => {
	let fail: (why: Error) => void = () => {};
	const read = vi
		.fn<LookupWire['read']>()
		.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)))
		.mockResolvedValueOnce(state());
	const lookup = new MusicLookup(wire({ read }));

	const older = lookup.load();
	await lookup.load();
	fail(new Error('offline'));
	await older;

	expect(lookup.failed).toBe(false);
	expect(lookup.state).not.toBeNull();
});

it("answers a test of the key the server refused in the server's words", async () => {
	const lookup = new MusicLookup(
		wire({ test: vi.fn().mockRejectedValue(refused('AcoustID is resting.')) })
	);
	await lookup.test();
	expect(lookup.tested).toEqual({ ok: false, said: 'AcoustID is resting.' });
	expect(lookup.testing).toBe(false);
});

it('says the server could not be reached when a test gets no answer at all', async () => {
	const lookup = new MusicLookup(wire({ test: vi.fn().mockRejectedValue(new Error('offline')) }));
	await lookup.test();
	expect(lookup.tested).toEqual({ ok: false, said: UNREACHABLE });
});

it('answers a refused press on Ask again, and reads where it stands again', async () => {
	const read = vi.fn<LookupWire['read']>().mockResolvedValue(state({ ask_again: 3 }));
	const lookup = new MusicLookup(
		wire({ read, askAgain: vi.fn().mockRejectedValue(refused('Add a key first.')) })
	);

	await expect(lookup.askAgain()).resolves.toEqual({ said: 'Add a key first.', ok: false });
	expect(lookup.asking).toBe(false);
	await vi.waitFor(() => expect(lookup.state?.ask_again).toBe(3));
});

it('keeps the key it had when saving or deleting one is refused, and says why', async () => {
	const lookup = new MusicLookup(
		wire({
			setKey: vi.fn().mockRejectedValue(refused('That key is too short.')),
			deleteKey: vi.fn().mockRejectedValue(new Error('offline'))
		})
	);
	await lookup.load();

	await expect(lookup.setKey('short')).resolves.toBe(false);
	expect(lookup.problem).toBe('That key is too short.');
	expect(lookup.busy).toBe(false);

	await expect(lookup.deleteKey()).resolves.toBe(false);
	expect(lookup.problem).toBe(UNREACHABLE);
	expect(lookup.state?.key_set).toBe(true);
});
