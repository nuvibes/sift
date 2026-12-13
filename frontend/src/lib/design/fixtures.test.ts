/* The DESIGN GALLERY's stand-in data: one real file and person borrowed from the library, asked
 * once however many specimens want them, and a music lookup that answers from memory. */

import { describe, expect, it, vi } from 'vitest';

const get = vi.hoisted(() =>
	vi.fn(async (path: string) =>
		path === '/assets' ? { items: [{ id: 'file-1' }] } : Promise.reject(new Error('offline'))
	)
);
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

const { borrowed, lookupInMemory } = await import('./fixtures.svelte');
const { LOOKUP_KEY } = await import('$lib/settings-ui/music-lookup.svelte');

describe('what the gallery borrows', () => {
	it('asks the library once, and keeps a file found and a person not found', async () => {
		const first = borrowed();
		borrowed();
		await vi.waitFor(() => expect(first.asked).toBe(true));
		expect(get).toHaveBeenCalledTimes(2);
		expect(first.assetId).toBe('file-1');
		expect(first.personId).toBeNull();
	});
});

describe('the music lookup from memory', () => {
	it('owes nothing until it is on and has a key, and sends nothing when tested', async () => {
		const lookup = lookupInMemory();
		expect((await lookup.read()).owed).toBe(0);

		await lookup.save({ [LOOKUP_KEY]: true });
		expect((await lookup.read()).ready).toBe(false);
		const keyed = await lookup.setKey('anything');
		expect(keyed.ready).toBe(true);
		expect(keyed.owed).toBe(3);

		expect((await lookup.test()).said).toBe('Nothing was sent. This is the gallery.');
		expect((await lookup.deleteKey()).key_set).toBe(false);
	});
});
