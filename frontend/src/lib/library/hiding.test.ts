import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { inParts, setHidden } from '$lib/library/hiding';

/* Putting things in the vault, from wherever the menu is. */

const shown = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: shown } }));
vi.mock('$lib/library/changes.svelte', () => ({ libraryChanges: { changed: vi.fn() } }));
/* The shared PIN prompt, answered by the test: true is a PIN that opened Hidden, false a Cancel. */
const opened = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/vault.svelte', () => ({ vaultPrompt: { ask: vi.fn(), opened } }));

function lastToast(): { message: string; tone?: string; action?: { run: () => void } } {
	const call = shown.mock.calls.at(-1) ?? [];
	return { message: String(call[0] ?? ''), ...(call[1] ?? {}) };
}

beforeEach(() => shown.mockReset());

describe('hiding something', () => {
	it('writes it, says so, and offers the way back', async () => {
		const set = vi.fn().mockResolvedValue(undefined);

		const moved = await setHidden(['c1'], true, { noun: 'Collection', set });

		expect(moved).toEqual(['c1']);
		expect(set).toHaveBeenCalledWith('c1', true);
		expect(lastToast().message).toMatch(/^Hid this Collection\. /);
		expect(
			lastToast().action,
			'nothing to undo with, and the row has left the screen'
		).toBeTruthy();
	});

	it('says what it did in the past tense, both ways', async () => {
		const set = vi.fn().mockResolvedValue(undefined);

		await setHidden(['a', 'b'], false, { noun: 'file', set });
		expect(lastToast().message).toBe('Unhid 2 files');

		await setHidden(['a'], false, { noun: 'file', set });
		expect(lastToast().message).toBe('Unhid this file');

		await setHidden(['a', 'b'], true, { noun: 'file', set, stays: true });
		expect(lastToast().message).toBe('Hid 2 files. Still shown here because Hidden is unlocked.');
	});

	it('names the one thing with a link while it can be seen, and never once Hidden is locked', async () => {
		const set = vi.fn().mockResolvedValue(undefined);
		const file = { text: 'clip.mp4', kind: 'asset', id: 'a' };
		const named = (id: string) => ({ ...file, id });

		await setHidden(['a'], false, { noun: 'file', set, named });
		expect(shown.mock.calls.at(-1)?.[0]).toEqual(['Unhid ', file]);

		await setHidden(['a'], true, { noun: 'file', set, named, stays: true });
		expect(shown.mock.calls.at(-1)?.[0]).toEqual([
			'Hid ',
			file,
			'. Still shown here because Hidden is unlocked.'
		]);

		await setHidden(['a'], true, { noun: 'file', set, named });
		expect(shown.mock.calls.at(-1)?.[0]).toBe('Hid this file. Unlock Hidden to see what you hid.');

		await setHidden(['a', 'b'], false, { noun: 'file', set, named });
		expect(shown.mock.calls.at(-1)?.[0]).toBe('Unhid 2 files');
	});

	it('has the name before the press takes the row off the screen', async () => {
		const rows = new Map([['a', 'clip.mp4']]);
		await setHidden(['a'], false, {
			noun: 'file',
			set: async () => {},
			forget: (id) => rows.delete(id),
			named: (id) => ({ text: rows.get(id) ?? 'gone', kind: 'asset', id })
		});
		expect(shown.mock.calls.at(-1)?.[0]).toContainEqual(
			expect.objectContaining({ text: 'clip.mp4' })
		);
	});

	it('undoes exactly what it moved, pointed the other way', async () => {
		const set = vi.fn().mockResolvedValue(undefined);
		await setHidden(['a', 'b'], true, { noun: 'file', set });
		set.mockClear();

		lastToast().action?.run();
		await vi.waitFor(() => expect(set).toHaveBeenCalledTimes(2));

		expect(set.mock.calls).toEqual([
			['a', false],
			['b', false]
		]);
	});

	it('takes the row off the screen before the list catches up', async () => {
		const forget = vi.fn();

		await setHidden(['p1'], true, {
			noun: 'person',
			plural: 'people',
			set: async () => {},
			forget
		});

		expect(forget).toHaveBeenCalledWith('p1');
	});
});

describe('a folder unhidden while files that left it stay hidden', () => {
	const harbor = { text: 'harbor', kind: 'folder', id: 'd1' };
	const hidden = { text: 'Hidden', kind: 'place', id: null, href: '/hidden' };
	const words = () => shown.mock.calls.at(-1)?.[0];
	const named = () => harbor;

	it('says how many, by the folder, with the way to them', async () => {
		const set = vi.fn().mockResolvedValue({ still_hidden: 1200 });
		await setHidden(['d1'], false, { noun: 'folder', set, named });
		expect(words()).toEqual([
			'Unhid ',
			harbor,
			'. 1,200 files that left harbor are still in ',
			hidden,
			'.'
		]);

		set.mockResolvedValue({ still_hidden: 1 });
		await setHidden(['d1'], false, { noun: 'folder', set, named });
		expect(words()).toContain('. 1 file that left harbor is still in ');
	});

	it('says nothing more where none do, or where the folder was hidden', async () => {
		const set = vi.fn().mockResolvedValue({ still_hidden: 0 });
		await setHidden(['d1'], false, { noun: 'folder', set, named });
		expect(words()).toEqual(['Unhid ', harbor]);

		await setHidden(['d1'], true, { noun: 'folder', set, named, stays: true });
		expect(wordsOf(words())).toBe('Hid harbor. Still shown here because Hidden is unlocked.');
	});

	it('counts them over several folders, sent one by one or together', async () => {
		const set = vi.fn().mockResolvedValue({ still_hidden: 2 });
		const said = 'Unhid 2 folders. 4 files that left the folders are still in Hidden.';
		await setHidden(['d1', 'd2'], false, { noun: 'folder', set });
		expect(wordsOf(words())).toBe(said);

		const setMany = vi.fn().mockResolvedValue({ changed: 2, skipped: 0, still_hidden: 4 });
		await setHidden(['d1', 'd2'], false, { noun: 'folder', set, setMany });
		expect(wordsOf(words())).toBe(said);
	});
});

describe('when it is refused', () => {
	/* The PIN is the only thing that opens the vault again, so hiding something without one is
	 * not hiding it. */
	it.each([401, 409])('says to set a PIN rather than that it broke (%i)', async (status) => {
		const set = vi.fn().mockRejectedValue(new ApiError(status, 'nope'));

		const moved = await setHidden(['a1'], true, { noun: 'file', set });

		expect(moved).toEqual([]);
		expect(lastToast().message).toContain('PIN');
		expect(lastToast().tone).toBe('error');
	});

	it('sends the refused straight to the PIN form', async () => {
		const set = vi.fn().mockRejectedValue(new ApiError(409, 'nope'));

		await setHidden(['a1'], true, { noun: 'file', set });

		expect(shown.mock.calls.at(-1)?.[0]).toContainEqual(
			expect.objectContaining({ text: 'Profile', href: '/settings/profile#profile.pin' })
		);
	});

	it('stops at the first failure instead of saying so six times', async () => {
		const set = vi.fn().mockRejectedValue(new Error('down'));

		await setHidden(['a', 'b', 'c'], true, { noun: 'file', set });

		expect(set).toHaveBeenCalledTimes(1);
		expect(shown).toHaveBeenCalledTimes(1);
	});

	it('still reports what got through before it stopped', async () => {
		// Half a hide is a real state on the server, and pretending otherwise leaves somebody with
		// no way back to the rows that did move.
		const set = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('down'));

		const moved = await setHidden(['a', 'b'], true, { noun: 'file', set });

		expect(moved).toEqual(['a']);
	});
});

/* A KIND WHOSE ENDPOINT TAKES A LIST. Files have one; the five named kinds do not, so the loop
 * above stays for them. */
describe('a kind that can be hidden a selection at a time', () => {
	const answered = {
		changed: 2,
		skipped: 0,
		reason: null,
		reason_many: null,
		vault_locked: false
	};

	it('sends more files than one request may name as several, answered as one', async () => {
		const ids = Array.from({ length: 1201 }, (_, at) => `f${at}`);
		const send = vi.fn(async (part: string[]) => ({
			...answered,
			changed: part.length - 1,
			still_hidden: 1,
			changed_ids: part.slice(1)
		}));

		const done = await inParts(send)(ids, true);

		expect(send.mock.calls.map(([part]) => part.length)).toEqual([500, 500, 201]);
		expect(done.changed).toBe(1198);
		expect(done.still_hidden).toBe(3);
		expect(done.changed_ids).toHaveLength(1198);
		expect(done.changed_ids?.[499]).toBe('f501');
	});

	it('stops at the request that leaves a file out', async () => {
		const ids = Array.from({ length: 1201 }, (_, at) => `f${at}`);
		const send = vi
			.fn()
			.mockResolvedValueOnce({ ...answered, changed: 500 })
			.mockResolvedValueOnce({ ...answered, changed: 3, skipped: 497, reason: 'why' });

		const done = await inParts(send)(ids, true);

		expect(send).toHaveBeenCalledTimes(2);
		expect([done.changed, done.skipped, done.reason]).toEqual([503, 497, 'why']);
	});

	it('sends the whole selection once instead of once per file', async () => {
		const set = vi.fn();
		const setMany = vi.fn().mockResolvedValue(answered);
		const forget = vi.fn();

		const moved = await setHidden(['a', 'b'], true, { noun: 'file', set, setMany, forget });

		expect(setMany.mock.calls).toEqual([[['a', 'b'], true]]);
		expect(set).not.toHaveBeenCalled();
		expect(moved).toEqual(['a', 'b']);
		expect(forget.mock.calls).toEqual([['a'], ['b']]);
		expect(lastToast().message).toContain('2 files');
	});

	it.each([
		[true, 'Hid 2 files. 1 file needed no change. Still shown here because Hidden is unlocked.'],
		[false, 'Unhid 2 files. 1 file needed no change.']
	])('says and undoes only the files that changed (hide: %s)', async (hide, said) => {
		const setMany = vi.fn().mockResolvedValue({ ...answered, changed_ids: ['a', 'c'] });
		const forget = vi.fn();
		const restore = vi.fn();
		const how = { noun: 'file', set: vi.fn(), setMany, restore };

		const moved = await setHidden(['a', 'b', 'c'], hide, {
			...how,
			...(hide ? { stays: true } : { forget })
		});

		expect(moved).toEqual(['a', 'c']);
		expect(lastToast().message).toBe(said);
		// A row taken off at the press that did not go comes back.
		expect(restore).toHaveBeenCalledTimes(hide ? 0 : 1);
		setMany.mockClear();
		lastToast().action?.run();
		await vi.waitFor(() => expect(setMany).toHaveBeenCalledTimes(1));
		expect(setMany.mock.calls).toEqual([[['a', 'c'], !hide]]);
	});

	it('names the one that changed, and offers no Undo where none did', async () => {
		const setMany = vi.fn().mockResolvedValue({ ...answered, changed: 1, changed_ids: ['b'] });
		const named = (id: string) => ({ text: `${id}.mp4`, kind: 'asset', id });
		const how = { noun: 'file', set: vi.fn(), setMany };

		await setHidden(['a', 'b', 'c'], false, { ...how, named });
		expect(shown.mock.calls.at(-1)?.[0]).toEqual([
			'Unhid ',
			named('b'),
			'. 2 files needed no change.'
		]);
		await setHidden(['a', 'b', 'c'], false, how);
		expect(lastToast().message).toBe('Unhid 1 file. 2 files needed no change.');

		setMany.mockResolvedValue({ ...answered, changed: 0, changed_ids: [] });
		expect(await setHidden(['a'], false, how)).toEqual([]);
		expect(lastToast().message).toBe('1 file needed no change.');
		expect(lastToast().action).toBeUndefined();
	});

	it('undoes the selection the same way it was sent', async () => {
		const setMany = vi.fn().mockResolvedValue(answered);
		await setHidden(['a', 'b'], true, { noun: 'file', set: vi.fn(), setMany });
		setMany.mockClear();

		lastToast().action?.run();
		await vi.waitFor(() => expect(setMany).toHaveBeenCalledTimes(1));

		expect(setMany.mock.calls).toEqual([[['a', 'b'], false]]);
	});

	/* The hide was made with Hidden locked, so the Undo is refused: the server resolves a hidden
	 * thing only for a session that has proved the PIN. */
	it('asks for the PIN when Undo meets a locked Hidden, then puts it back', async () => {
		const setMany = vi.fn().mockResolvedValue(answered);
		await setHidden(['a'], true, { noun: 'file', set: vi.fn(), setMany });
		setMany.mockReset();
		setMany
			.mockResolvedValueOnce({ ...answered, changed: 0, skipped: 1, vault_locked: true })
			.mockResolvedValueOnce(answered);
		opened.mockReset().mockResolvedValue(true);
		const undo = lastToast().action;
		shown.mockClear();

		undo?.run();
		await vi.waitFor(() => expect(setMany).toHaveBeenCalledTimes(2));

		expect(opened).toHaveBeenCalledTimes(1);
		expect(opened).toHaveBeenCalledWith('Undo hiding');
		expect(setMany.mock.calls).toEqual([
			[['a'], false],
			[['a'], false]
		]);
		expect(shown, 'the way back worked, so there is nothing to say').not.toHaveBeenCalled();
	});

	it('leaves it hidden and says so when the PIN prompt is cancelled', async () => {
		const setMany = vi.fn().mockResolvedValue(answered);
		await setHidden(['a'], true, { noun: 'file', set: vi.fn(), setMany });
		setMany
			.mockReset()
			.mockResolvedValue({ ...answered, changed: 0, skipped: 1, vault_locked: true });
		opened.mockReset().mockResolvedValue(false);
		const undo = lastToast().action;
		shown.mockClear();

		undo?.run();
		await vi.waitFor(() => expect(shown).toHaveBeenCalled());

		expect(setMany, 'no second try without the PIN').toHaveBeenCalledTimes(1);
		expect(lastToast().message).toBe('This file stayed hidden, because Hidden is still locked');
		expect(lastToast().action, 'they just said no to the prompt').toBeUndefined();
	});

	/* A kind with no list endpoint writes one id at a time, and a hidden id answers the 404 an
	 * unknown one gets while Hidden is locked. That is the same refusal and gets the same prompt. */
	it('reads a 404 on a single undo as the same refusal, and tries once more after the PIN', async () => {
		const set = vi.fn().mockResolvedValue(undefined);
		await setHidden(['c1'], true, { noun: 'Collection', set });
		set
			.mockReset()
			.mockRejectedValueOnce(new ApiError(404, 'no such'))
			.mockResolvedValue(undefined);
		opened.mockReset().mockResolvedValue(true);
		const undo = lastToast().action;
		shown.mockClear();

		undo?.run();
		await vi.waitFor(() => expect(set).toHaveBeenCalledTimes(2));

		expect(opened).toHaveBeenCalledTimes(1);
		expect(set.mock.calls).toEqual([
			['c1', false],
			['c1', false]
		]);
	});

	it('asks only once: a second refusal after the PIN is a failure, not another prompt', async () => {
		const set = vi.fn().mockResolvedValue(undefined);
		await setHidden(['c1'], true, { noun: 'Collection', set });
		set.mockReset().mockRejectedValue(new ApiError(404, 'no such'));
		opened.mockReset().mockResolvedValue(true);
		const undo = lastToast().action;
		shown.mockClear();

		undo?.run();
		await vi.waitFor(() => expect(shown).toHaveBeenCalled());

		expect(opened).toHaveBeenCalledTimes(1);
		expect(lastToast().message).toBe("That change couldn't be undone");
	});

	it('takes the rows off at the press, before the answer, with no timer between', async () => {
		vi.useFakeTimers();
		try {
			const forget = vi.fn();
			let answer: (done: typeof answered) => void = () => {};
			const setMany = vi.fn(() => new Promise<typeof answered>((resolve) => (answer = resolve)));

			const going = setHidden(['a', 'b'], true, { noun: 'file', set: vi.fn(), setMany, forget });

			expect(forget.mock.calls, 'gone at the press').toEqual([['a'], ['b']]);
			expect(setMany).toHaveBeenCalledTimes(1);
			answer(answered);
			expect(await going).toEqual(['a', 'b']);
			expect(vi.getTimerCount(), 'nothing waits on a clock').toBe(0);
			expect(forget).toHaveBeenCalledTimes(2);
		} finally {
			vi.useRealTimers();
		}
	});

	it('reads the wall again when only some of it went', async () => {
		/* The reply says how many were left out and never which (naming the rows a vault is
		 * concealing would undo the request in the act of confirming it), so a row put back by id
		 * here would be a guess. One re-read is the only thing that can be right. */
		const forget = vi.fn();
		const restore = vi.fn();
		const setMany = vi
			.fn()
			.mockResolvedValue({ ...answered, changed: 1, skipped: 1, reason: 'It is in Hidden.' });

		const moved = await setHidden(['a', 'b'], true, {
			noun: 'file',
			set: vi.fn(),
			setMany,
			forget,
			restore
		});

		expect(moved).toEqual([]);
		expect(restore).toHaveBeenCalledTimes(1);
		expect(lastToast().message).toContain("couldn't be included");
	});

	it('reads the wall again when the request failed whole', async () => {
		const restore = vi.fn();
		const setMany = vi.fn().mockRejectedValue(new Error('down'));

		await setHidden(['a'], true, { noun: 'file', set: vi.fn(), setMany, forget: vi.fn(), restore });

		expect(restore).toHaveBeenCalledTimes(1);
	});

	it('still says to set a PIN when the whole request is refused', async () => {
		const setMany = vi.fn().mockRejectedValue(new ApiError(409, 'nope'));

		const moved = await setHidden(['a', 'b'], true, { noun: 'file', set: vi.fn(), setMany });

		expect(moved).toEqual([]);
		expect(lastToast().message).toContain('PIN');
	});
});

/* ONE COPY OF THE SENTENCE, and a ratchet at zero other copies. */
describe('the vault refusal', () => {
	const A_SECOND_COPY = /Create a PIN in /;
	const THE_ONE_PLACE = 'lib/library/hiding.ts';

	it('is written in one place and nowhere else in the client', async () => {
		const { readFileSync, readdirSync } = await import('node:fs');
		const { join, relative, resolve } = await import('node:path');
		const { fileURLToPath } = await import('node:url');
		const root = resolve(fileURLToPath(import.meta.url), '..', '..', '..');

		const found: string[] = [];
		const walk = (at: string): void => {
			for (const entry of readdirSync(at, { withFileTypes: true })) {
				const here = join(at, entry.name);
				if (entry.isDirectory()) {
					walk(here);
				} else if (/\.(svelte|ts)$/.test(entry.name) && !entry.name.includes('.test.')) {
					if (A_SECOND_COPY.test(readFileSync(here, 'utf8'))) {
						found.push(relative(root, here).split('\\').join('/'));
					}
				}
			}
		};
		walk(root);

		expect(found, 'nothing says it at all: the rule has stopped being written').toContain(
			THE_ONE_PLACE
		);
		for (const where of found) {
			expect(where, `${where} writes the vault refusal again; call setHidden instead`).toBe(
				THE_ONE_PLACE
			);
		}
	});
});
