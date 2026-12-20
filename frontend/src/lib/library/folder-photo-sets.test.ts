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
const left = (name: string, why: Why) => ({ folder_id: `id-${name}`, name, why });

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
			'Clips has no photos of its own',
			'A Photo Set holds the photos directly in a folder',
			'1 folder is gone or out of reach',
			"Open the folder again to see what's there now"
		]);
	});

	it('counts what it created, says what it left, and offers Undo of exactly that press', async () => {
		const onundone = vi.fn();
		mocks.undo.mockResolvedValue({ undone: true, put_back: 2, of: 2, said: null });

		tellCreated(
			{
				created: [
					{ id: 's1', name: 'Garden', folder_id: 'f1' },
					{ id: 's2', name: 'Pier', folder_id: 'f2' }
				],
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
		tellCreated(
			{ created: [{ id: 's1', name: 'Garden', folder_id: 'f1' }], left: [], receipt: 'r' },
			vi.fn()
		);
		tellCreated({ created: [], left: [left('Clips', 'no_photos')], receipt: null }, vi.fn());

		// One sentence, so no full stop; the set's name is a piece that opens it.
		expect(text(mocks.shown[0].words)).toBe('Created the Photo Set Garden');
		expect(mocks.shown[0].words).toContainEqual(
			expect.objectContaining({ kind: 'photo_set', id: 's1', text: 'Garden' })
		);
		expect(text(mocks.shown[1].words)).toBe(
			'Clips has no photos of its own. A Photo Set holds the photos directly in a folder.'
		);
		expect(mocks.shown[1].options?.action).toBeUndefined();
	});
});
