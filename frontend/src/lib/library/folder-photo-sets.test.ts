import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	shown: [] as { words: unknown; options: Record<string, unknown> | undefined }[],
	undo: vi.fn()
}));

vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: {
		show: (words: unknown, options?: Record<string, unknown>) => {
			mocks.shown.push({ words, options });
			return mocks.shown.length;
		}
	}
}));
vi.mock('$lib/api/history', () => ({ undoDecision: mocks.undo }));

import { leftSaid, tellCreated } from './folder-photo-sets';

type Why = 'already' | 'no_photos' | 'not_found';
const left = (name: string, why: Why, zip: string | null = null) => ({
	folder_id: `id-${name}`,
	name,
	why,
	zip
});
const made = (id: string, name: string, pictures = 2, filling = false) => ({
	id,
	name,
	folder_id: `folder-${id}`,
	zip: null,
	pictures,
	filling
});

/** A toast's words as read: its pieces' text in order. */
const text = (words: unknown): string =>
	typeof words === 'string'
		? words
		: (words as (string | { text: string })[])
				.map((one) => (typeof one === 'string' ? one : one.text))
				.join('');

beforeEach(() => {
	mocks.shown.length = 0;
	mocks.undo.mockReset();
});

describe('what a press over folders says', () => {
	it('says each reason once, naming the folders', () => {
		expect(
			leftSaid([
				left('Beach', 'already'),
				left('Dunes', 'already'),
				left('Clips', 'no_photos'),
				left('', 'not_found')
			])
		).toEqual([
			'Beach and Dunes are already Photo Sets',
			"Clips doesn't have any photos of its own",
			'A Photo Set only includes the photos directly in a folder, not in its subfolders',
			'1 folder is missing or not connected',
			"Open the folder again to see what's there now"
		]);
	});

	it('says a ZIP file by its name, in the same sentences as a folder', () => {
		expect(
			leftSaid([
				left('Beach', 'already'),
				left('trip.zip', 'already', 'trip.zip'),
				left('empty.zip', 'no_photos', 'empty.zip'),
				left('', 'not_found'),
				left('gone.zip', 'not_found', 'gone.zip')
			])
		).toEqual([
			'Beach and trip.zip are already Photo Sets',
			'empty.zip has no photos in it',
			'1 folder and gone.zip are missing or not connected',
			"Open the folder again to see what's there now"
		]);
		expect(leftSaid([left('gone.zip', 'not_found', 'gone.zip')])).toEqual([
			'gone.zip is missing or not connected',
			"Open the folder again to see what's there now"
		]);
	});

	it('counts what it created, says what it left, and offers Undo of exactly that press', async () => {
		const onundone = vi.fn();
		mocks.undo.mockResolvedValue({ undone: true, put_back: 2, of: 2, said: null });

		tellCreated(
			{
				created: [made('s1', 'Garden'), made('s2', 'Pier')],
				left: [left('Beach', 'already')],
				receipt: 'receipt-1'
			},
			onundone
		);

		const [toast] = mocks.shown;
		expect(text(toast.words)).toBe('Created 2 Photo Sets. Beach is already a Photo Set.');
		const action = toast.options?.action as { label: string; run: () => void };
		expect(action.label).toBe('Undo');
		action.run();
		await vi.waitFor(() => expect(onundone).toHaveBeenCalled());
		expect(mocks.undo).toHaveBeenCalledWith('receipt-1');
		expect(mocks.shown.at(-1)?.words).toBe('Removed 2 Photo Sets');
	});

	it('names the one set it created, and offers no Undo when nothing was created', () => {
		tellCreated({ created: [made('s1', 'Garden')], left: [], receipt: 'r' }, vi.fn());
		tellCreated({ created: [], left: [left('Clips', 'no_photos')], receipt: null }, vi.fn());

		// One sentence, so no full stop; the set's name is a piece that opens it.
		expect(text(mocks.shown[0].words)).toBe('Created the Photo Set Garden');
		expect(mocks.shown[0].words).toContainEqual(
			expect.objectContaining({ kind: 'photo_set', id: 's1', text: 'Garden' })
		);
		expect(text(mocks.shown[1].words)).toBe(
			"Clips doesn't have any photos of its own. A Photo Set only includes the photos directly in a folder, not in its subfolders."
		);
		expect(mocks.shown[1].options?.action).toBeUndefined();
	});

	it('says the pictures are still being added while the press leaves them to the task', () => {
		tellCreated({ created: [made('s1', 'Harbour', 6000, true)], left: [], receipt: 'r' }, vi.fn());
		tellCreated(
			{
				created: [made('s1', 'Harbour', 1, true), made('s2', 'Pier', 2, false)],
				left: [],
				receipt: 'r'
			},
			vi.fn()
		);

		expect(text(mocks.shown[0].words)).toBe(
			'Created the Photo Set Harbour. Adding 6,000 pictures to the Photo Set.'
		);
		expect(text(mocks.shown[1].words)).toBe(
			'Created 2 Photo Sets. Adding 1 picture to the Photo Sets.'
		);
	});
});

describe('undoing the press', () => {
	const press = { receipt: 'r1', created: [made('s1', 'garden')], left: [] };
	const undoPressed = async () => {
		tellCreated(press as never, vi.fn());
		(mocks.shown[0].options as { action: { run: () => void } }).action.run();
		await vi.waitFor(() => expect(mocks.shown).toHaveLength(2));
		return mocks.shown[1].words;
	};

	it('links the set it kept, from the pieces of the answer', async () => {
		const pieces = [
			{ text: 'The Photo Set ' },
			{ text: 'garden', kind: 'photo_set', id: 's1' },
			{ text: ' was changed since, so Sift kept the Photo Set.' }
		];
		mocks.undo.mockResolvedValue({ undone: 0, said: text(pieces), pieces });

		expect(await undoPressed()).toEqual(pieces);
	});

	it('says the plain words where the answer has no pieces', async () => {
		mocks.undo.mockResolvedValue({ undone: 1, said: null, pieces: [] });

		expect(await undoPressed()).toBe('Removed the Photo Set');
	});
});
