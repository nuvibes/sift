import { beforeEach, describe, expect, it, vi } from 'vitest';

import { canPreview, HoverPreviews } from '$lib/grid/hover-preview.svelte';

beforeEach(() => {
	vi.stubGlobal('URL', {
		createObjectURL: (blob: Blob) => `blob:${blob.size}`,
		revokeObjectURL: () => {}
	});
});

function clips(asked: string[]) {
	return vi.fn(async (source: string) => {
		asked.push(String(source));
		return { ok: true, blob: async () => new Blob(['clip']) } as unknown as Response;
	});
}

describe('which tiles have a clip at all', () => {
	it('a video does', () => {
		expect(canPreview({ media_type: 'video' })).toBe(true);
	});

	it('and so does a GIF', () => {
		expect(canPreview({ media_type: 'gif' })).toBe(true);
	});

	it('a still image does not', () => {
		expect(canPreview({ media_type: 'image' })).toBe(false);
	});

	it('and a concealed file does not, whatever it is', () => {
		expect(canPreview({ media_type: 'video', concealed: true })).toBe(false);
	});
});

describe('the cursor moving over a wall', () => {
	it('only the tile under the cursor is playing', () => {
		const previews = new HoverPreviews();

		previews.enter({ id: 'a' }, true, false);

		expect(previews.playing('a')).toBe(true);
		expect(previews.playing('b')).toBe(false);
	});

	it('leaving a tile stops it', () => {
		const previews = new HoverPreviews();
		previews.enter({ id: 'a' }, true, false);

		previews.enter({ id: 'a' }, false, false);

		expect(previews.playing('a')).toBe(false);
		expect(previews.hovered).toBeNull();
	});

	it('crossing from one tile to the next leaves the new one playing', () => {
		const previews = new HoverPreviews();
		previews.enter({ id: 'a' }, true, false);

		previews.enter({ id: 'b' }, true, false);
		previews.enter({ id: 'a' }, false, false);

		expect(previews.playing('b')).toBe(true);
		expect(previews.playing('a')).toBe(false);
	});
});

describe('fetching the clip', () => {
	it('asks for the address the server actually serves clips on', async () => {
		const asked: string[] = [];
		vi.stubGlobal('fetch', clips(asked));
		const previews = new HoverPreviews();

		previews.enter({ id: 'abc' }, true, true);
		await vi.waitFor(() => expect(previews.srcFor('abc')).toBeDefined());

		expect(asked).toEqual(['/api/assets/abc/preview']);
	});

	it('carries the token the server sent, so the clip can be kept without asking again', async () => {
		const asked: string[] = [];
		vi.stubGlobal('fetch', clips(asked));
		const previews = new HoverPreviews();

		previews.enter({ id: 'abc', art: 'f3a1b2c4' }, true, true);
		await vi.waitFor(() => expect(previews.srcFor('abc')).toBeDefined());

		expect(asked).toEqual(['/api/assets/abc/preview?v=f3a1b2c4']);
	});

	it('a tile with no clip is pointed at without asking for one', async () => {
		const asked: string[] = [];
		vi.stubGlobal('fetch', clips(asked));
		const previews = new HoverPreviews();

		previews.enter({ id: 'still' }, true, false);
		await Promise.resolve();

		expect(asked).toEqual([]);
		expect(previews.srcFor('still')).toBeUndefined();
		expect(previews.playing('still')).toBe(true);
	});

	it('hands nothing back until the clip has arrived', async () => {
		let answer: (value: Response) => void = () => {};
		vi.stubGlobal(
			'fetch',
			vi.fn(() => new Promise<Response>((resolve) => (answer = resolve)))
		);
		const previews = new HoverPreviews();

		previews.enter({ id: 'abc' }, true, true);
		await Promise.resolve();
		expect(previews.srcFor('abc')).toBeUndefined();

		answer({ ok: true, blob: async () => new Blob(['clip']) } as unknown as Response);
		await vi.waitFor(() => expect(previews.srcFor('abc')).toBeDefined());
	});

	it('a clip that is not built yet leaves the still in place', async () => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => ({ ok: false }) as unknown as Response)
		);
		const previews = new HoverPreviews();

		previews.enter({ id: 'abc' }, true, true);
		await Promise.resolve();
		await Promise.resolve();

		expect(previews.srcFor('abc')).toBeUndefined();
	});

	it('gives every object url back when the screen goes', async () => {
		const revoked: string[] = [];
		vi.stubGlobal('URL', {
			createObjectURL: (blob: Blob) => `blob:${blob.size}`,
			revokeObjectURL: (url: string) => revoked.push(url)
		});
		vi.stubGlobal('fetch', clips([]));
		const previews = new HoverPreviews();
		previews.enter({ id: 'a' }, true, true);
		await vi.waitFor(() => expect(previews.srcFor('a')).toBeDefined());

		previews.dispose();

		expect(revoked).toHaveLength(1);
		expect(previews.hovered).toBeNull();
		expect(previews.playing('a')).toBe(false);
		expect(previews.srcFor('a')).toBeUndefined();
	});
});
