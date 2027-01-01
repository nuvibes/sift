import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import {
	DISMISS_AFTER_MS,
	ERROR_DISMISS_AFTER_MS,
	MAX_STACKED,
	oneSentence,
	toasts
} from './toasts.svelte';
import { place, thing } from '$lib/components/common/toast-pieces';

beforeEach(() => {
	vi.useFakeTimers();
	toasts.clear();
});

afterEach(() => {
	toasts.clear();
	vi.useRealTimers();
});

describe('a message that is not an error', () => {
	it('takes itself away', () => {
		toasts.show('Tagged, nothing moved');
		expect(toasts.items).toHaveLength(1);

		vi.advanceTimersByTime(DISMISS_AFTER_MS);

		expect(toasts.items).toHaveLength(0);
	});

	it('stays until it has had its full time', () => {
		toasts.show('Saved', { tone: 'success' });

		vi.advanceTimersByTime(DISMISS_AFTER_MS - 1);

		expect(toasts.items).toHaveLength(1);
	});
});

describe('an error', () => {
	it('outlasts the quiet ones, then takes itself away', () => {
		toasts.show('That download failed', { tone: 'error' });

		vi.advanceTimersByTime(DISMISS_AFTER_MS);
		expect(toasts.items).toHaveLength(1);
		expect(toasts.items[0].message).toBe('That download failed');

		vi.advanceTimersByTime(ERROR_DISMISS_AFTER_MS - DISMISS_AFTER_MS);
		expect(toasts.items).toHaveLength(0);
	});

	it('can be taken away by hand before its time is up', () => {
		const id = toasts.show('That download failed', { tone: 'error' });

		vi.advanceTimersByTime(DISMISS_AFTER_MS);
		expect(toasts.items).toHaveLength(1);

		toasts.dismiss(id);
		expect(toasts.items).toHaveLength(0);
	});

	it('is not pushed out by things that went right', () => {
		toasts.show('That download failed', { tone: 'error' });
		toasts.show('Tagged');
		toasts.show('Tagged');
		toasts.show('Tagged');

		expect(toasts.items.some((t) => t.tone === 'error')).toBe(true);
	});

	it('gives way to a newer error once every slot is one', () => {
		toasts.show('first failure', { tone: 'error' });
		toasts.show('second failure', { tone: 'error' });
		toasts.show('third failure', { tone: 'error' });
		toasts.show('fourth failure', { tone: 'error' });

		expect(toasts.items).toHaveLength(MAX_STACKED);
		expect(toasts.items.map((t) => t.message)).toEqual([
			'second failure',
			'third failure',
			'fourth failure'
		]);
	});

	it('does not keep the others from leaving', () => {
		toasts.show('That download failed', { tone: 'error' });
		toasts.show('Tagged');

		vi.advanceTimersByTime(DISMISS_AFTER_MS);

		expect(toasts.items.map((t) => t.tone)).toEqual(['error']);
	});
});

describe('the stack', () => {
	it('never grows past three', () => {
		for (let i = 0; i < 6; i++) toasts.show(`message ${i}`);

		expect(toasts.items).toHaveLength(MAX_STACKED);
	});

	it('drops the oldest, so the newest is always the one you can see', () => {
		toasts.show('first');
		toasts.show('second');
		toasts.show('third');
		toasts.show('fourth');

		expect(toasts.items.map((t) => t.message)).toEqual(['second', 'third', 'fourth']);
	});

	it('forgets the timer of a message it dropped', () => {
		toasts.show('first');
		for (let i = 0; i < MAX_STACKED; i++) toasts.show(`later ${i}`);

		const before = toasts.items.length;
		vi.advanceTimersByTime(DISMISS_AFTER_MS * 2);

		expect(before).toBe(MAX_STACKED);
		expect(toasts.items).toHaveLength(0);
	});
});

describe('an action', () => {
	it('runs, and takes the message with it', () => {
		const undo = vi.fn();
		toasts.show('Moved to trash', { action: { label: 'Undo', run: undo } });

		const toast = toasts.items[0];
		toast.action?.run();
		toasts.dismiss(toast.id);

		expect(undo).toHaveBeenCalledOnce();
		expect(toasts.items).toHaveLength(0);
	});
});

describe('a toast carrying progress', () => {
	it('does not leave on its own while the work is running', () => {
		toasts.show('Getting clip.mp4 ready...', { progress: { value: 0, max: 100 } });

		vi.advanceTimersByTime(ERROR_DISMISS_AFTER_MS * 3);

		expect(toasts.items).toHaveLength(1);
	});

	it('moves along, keeping its message unless a new one is given', () => {
		const id = toasts.show('Getting clip.mp4 ready...', { progress: { value: 0, max: 100 } });

		toasts.advance(id, { value: 40, max: 100 });

		expect(toasts.items[0]?.progress).toEqual({ value: 40, max: 100 });
		expect(toasts.items[0]?.message).toBe('Getting clip.mp4 ready...');
	});

	it('starts an ordinary timer once the work is over', () => {
		const id = toasts.show('Getting clip.mp4 ready...', { progress: { value: 0, max: 100 } });

		toasts.settle(id, 'clip.mp4 is ready. Drag it again.', 'success');

		expect(toasts.items[0]?.progress).toBeUndefined();
		expect(toasts.items[0]?.message).toBe('clip.mp4 is ready. Drag it again.');
		vi.advanceTimersByTime(DISMISS_AFTER_MS + 1);
		expect(toasts.items).toHaveLength(0);
	});

	it('does not come back after it has been dismissed', () => {
		const id = toasts.show('Getting clip.mp4 ready...', { progress: { value: 0, max: 100 } });
		toasts.dismiss(id);

		toasts.advance(id, { value: 90, max: 100 });
		toasts.settle(id, 'Ready.', 'success');

		expect(toasts.items).toHaveLength(0);
	});

	it('carries an unknown position as null rather than as zero', () => {
		const id = toasts.show('Getting clip.mp4 ready...', { progress: { value: null, max: 0 } });
		toasts.advance(id, { value: null, max: 0 });

		expect(toasts.items[0]?.progress?.value).toBeNull();
	});
});

describe('a message somebody is reading', () => {
	it('does not leave while it is being held', () => {
		const id = toasts.show('Tagged, nothing moved');
		vi.advanceTimersByTime(1000);
		toasts.hold(id);

		vi.advanceTimersByTime(DISMISS_AFTER_MS * 5);

		expect(toasts.items).toHaveLength(1);
	});

	it('is given back exactly what was left, and not the whole time again', () => {
		const id = toasts.show('Tagged, nothing moved');
		vi.advanceTimersByTime(DISMISS_AFTER_MS - 1000);
		toasts.hold(id);
		vi.advanceTimersByTime(60_000);
		toasts.release(id);

		vi.advanceTimersByTime(900);
		expect(toasts.items).toHaveLength(1);
		vi.advanceTimersByTime(200);
		expect(toasts.items).toHaveLength(0);
	});

	it('a clock that was never started is not banked, so holding a running job is nothing', () => {
		const id = toasts.show('Downloading...', { progress: { value: null, max: 1 } });
		toasts.hold(id);
		toasts.release(id);

		vi.advanceTimersByTime(ERROR_DISMISS_AFTER_MS * 5);
		expect(toasts.items).toHaveLength(1);
	});

	it('needs every hold released, not just one of them', () => {
		const id = toasts.show('Tagged, nothing moved');
		toasts.hold(id);
		toasts.hold(id);
		toasts.release(id);

		vi.advanceTimersByTime(DISMISS_AFTER_MS * 3);
		expect(toasts.items).toHaveLength(1);

		toasts.release(id);
		vi.advanceTimersByTime(DISMISS_AFTER_MS + 1);
		expect(toasts.items).toHaveLength(0);
	});

	it('holds a job that settles under the pointer, rather than starting its clock', () => {
		const id = toasts.show('Downloading...', { progress: { value: null, max: 1 } });
		toasts.hold(id);
		toasts.settle(id, 'Downloaded.', 'success');

		vi.advanceTimersByTime(DISMISS_AFTER_MS * 3);
		expect(toasts.items).toHaveLength(1);

		toasts.release(id);
		vi.advanceTimersByTime(DISMISS_AFTER_MS + 1);
		expect(toasts.items).toHaveLength(0);
	});

	it('an error held and let go still gets the longer time', () => {
		const id = toasts.show('That did not work', { tone: 'error' });
		toasts.hold(id);
		vi.advanceTimersByTime(60_000);
		toasts.release(id);

		vi.advanceTimersByTime(DISMISS_AFTER_MS + 1);
		expect(toasts.items).toHaveLength(1);
		vi.advanceTimersByTime(ERROR_DISMISS_AFTER_MS);
		expect(toasts.items).toHaveLength(0);
	});

	it('releasing something that was never held does nothing at all', () => {
		const id = toasts.show('Tagged, nothing moved');
		toasts.release(id);

		vi.advanceTimersByTime(DISMISS_AFTER_MS - 100);
		expect(toasts.items).toHaveLength(1);
		vi.advanceTimersByTime(200);
		expect(toasts.items).toHaveLength(0);
	});
});

describe('a message that names something', () => {
	it('keeps the thing as a piece with its kind and id, beside the words', () => {
		toasts.show(['The file was added to the Photo Set ', thing('photo_set', 'ps1', 'beach days')]);

		expect(toasts.items[0].pieces).toEqual([
			{
				text: 'The file was added to the Photo Set ',
				kind: null,
				id: null,
				href: null,
				gone: false,
				rest: [],
				lead: ''
			},
			{
				text: 'beach days',
				kind: 'photo_set',
				id: 'ps1',
				href: null,
				gone: false,
				rest: [],
				lead: ''
			}
		]);
		expect(toasts.items[0].message).toBe('The file was added to the Photo Set beach days');
	});

	it('takes the stop off one sentence ending in words, and never cuts a name', () => {
		toasts.show(['Sift is reading ', thing('folder', 'r1', 'Clips'), ' where it is now.']);
		toasts.show(['Renamed to ', thing('site', 's1', 'acme inc.')]);

		expect(toasts.items[0].message).toBe('Sift is reading Clips where it is now');
		expect(toasts.items[0].pieces.at(-1)?.text).toBe(' where it is now');
		expect(toasts.items[1].message).toBe('Renamed to acme inc.');
	});

	it('keeps every stop where the words are several sentences', () => {
		toasts.show([
			'Removed ',
			thing('folder', 'r1', 'Clips'),
			' from Sift. The files are still on your disk.'
		]);

		expect(toasts.items[0].message).toBe(
			'Removed Clips from Sift. The files are still on your disk.'
		);
	});

	it('carries a place by its address', () => {
		toasts.show(['Follow it in ', place('Activity', '/settings/jobs')]);

		expect(toasts.items[0].pieces[1]).toMatchObject({ text: 'Activity', href: '/settings/jobs' });
	});

	it('reads the words before a press that opens the rest, and keeps what it opens', () => {
		const rest = [{ text: ', ' }, thing('asset', 'f2', 'two.mp4')];
		toasts.show([
			'Kept ',
			thing('asset', 'f1', 'one.mp4'),
			{ text: '1 more', lead: ' and ', rest }
		]);

		expect(toasts.items[0].message).toBe('Kept one.mp4 and 1 more');
		expect(toasts.items[0].pieces.at(-1)?.rest[1]).toMatchObject({ kind: 'asset', id: 'f2' });
	});

	it('draws a plain message as one run of words', () => {
		toasts.show('Link copied');

		expect(toasts.items[0].pieces).toHaveLength(1);
		expect(toasts.items[0].pieces[0]).toMatchObject({ text: 'Link copied', kind: null });
	});
});

describe('the full stop on a toast', () => {
	it('takes a lone stop off a message that is one sentence', () => {
		toasts.show('Link copied.');

		expect(toasts.items[0].message).toBe('Link copied');
	});

	it('leaves every stop on a message that is two', () => {
		toasts.show('Downloaded. The file is in your downloads folder, ready to drag anywhere.');

		expect(toasts.items[0].message).toBe(
			'Downloaded. The file is in your downloads folder, ready to drag anywhere.'
		);
	});

	it('leaves a message that is still running whole', () => {
		toasts.show('Downloading...', { icon: 'download' });

		expect(toasts.items[0].message).toBe('Downloading...');
	});

	it('leaves a question and an exclamation alone', () => {
		toasts.show('Is that the right file?');
		toasts.show('Careful!');

		expect(toasts.items.map((one) => one.message)).toEqual(['Is that the right file?', 'Careful!']);
	});

	it('applies the same rule to the words a finished job settles with', () => {
		const id = toasts.show('Working...', { progress: { value: null, max: 1 } });
		toasts.settle(id, 'That is done.', 'success');

		expect(toasts.items[0].message).toBe('That is done');
	});

	it('is a rule about sentences, not about the words the caller happened to write', () => {
		toasts.show('Sift is not allowed to change files in Videos.', { tone: 'error' });

		expect(toasts.items[0].message).toBe('Sift is not allowed to change files in Videos');
	});

	it('says whether a message holds one sentence or several', () => {
		expect(oneSentence('Link copied.')).toBe(true);
		expect(oneSentence('Tagged 4 files')).toBe(true);
		expect(
			oneSentence('Downloaded. The file is in your downloads folder, ready to drag anywhere.')
		).toBe(false);
		expect(oneSentence('Is that right? It looked wrong.')).toBe(false);
	});
});

describe('a fault in Sift itself', () => {
	const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';
	const SAID = `Something went wrong in Sift. Reference: ${REFERENCE}.`;
	const fault = () => new ApiError(500, SAID, SAID, undefined, false, false, undefined, REFERENCE);
	const last = () => toasts.items[toasts.items.length - 1];

	it('is said with its reference, in place of the words the screen had', () => {
		toasts.show("That tag couldn't be added", { tone: 'error', failure: fault() });

		expect(last()).toMatchObject({ message: SAID, reference: REFERENCE, tone: 'error' });
		expect(last().pieces.map((one) => one.text)).toEqual([SAID]);
	});

	it('is known in a sentence a screen kept of it, alone or after its own words', () => {
		toasts.show(SAID, { tone: 'error' });
		expect(last()).toMatchObject({ message: SAID, reference: REFERENCE });

		toasts.show(['2 folders were left alone', `. ${SAID}`], { tone: 'error' });
		expect(last()).toMatchObject({
			message: `2 folders were left alone. ${SAID}`,
			reference: REFERENCE
		});
	});

	it('is said by a toast whose work ended in one', () => {
		const id = toasts.show('Getting the file', { progress: { value: null, max: 1 } });
		toasts.settle(id, "Sift couldn't get the file", 'error', fault());

		expect(last()).toMatchObject({ message: SAID, reference: REFERENCE });
	});

	it('leaves its reference after words that also say what did succeed', () => {
		toasts.show([thing('tag', 't1', 'Beach'), ' was added, but its picture is missing'], {
			tone: 'error',
			partFailure: fault()
		});

		expect(last()).toMatchObject({
			message: `Beach was added, but its picture is missing. Reference: ${REFERENCE}.`,
			reference: REFERENCE
		});
		expect(last().pieces[0]).toMatchObject({ text: 'Beach', kind: 'tag', id: 't1' });

		toasts.show('Beach was added', { partFailure: new ApiError(503, 'Busy.') });
		expect(last().message).toBe('Beach was added');
		expect(last().reference).toBeUndefined();
	});

	it('leaves the words alone for every other failure', () => {
		for (const failure of [undefined, null, new Error('no'), new ApiError(503, 'Busy.')]) {
			toasts.show("That tag couldn't be added", { tone: 'error', failure });

			expect(last().message).toBe("That tag couldn't be added");
			expect(last().reference).toBeUndefined();
		}
	});
});
