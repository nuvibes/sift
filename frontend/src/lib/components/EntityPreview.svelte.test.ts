import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const asked = vi.fn();
vi.mock('$lib/api/client', () => ({
	api: {
		get: (path: string) => asked(path)
	},
	ApiError: class extends Error {}
}));

const Probe = (await import('./EntityPreviewProbe.test.svelte')).default;
const { entityPicture } = await import('./EntityPreview.svelte');

let instance: ReturnType<typeof mount> | null = null;

let boxes: { box_name: string }[] = [];

let made: {
	kind: string;
	via?: string | null;
	act?: string | null;
	box_id?: string | null;
	box_name?: string | null;
	box_slug?: string | null;
} | null = null;

function askedFor(prefix: string): string[] {
	return asked.mock.calls.map((call) => String(call[0])).filter((path) => path.startsWith(prefix));
}

beforeEach(() => {
	asked.mockReset();
	boxes = [];
	made = null;
	asked.mockImplementation((path: string) => {
		if (path.startsWith('/stash-boxes/links/'))
			return Promise.resolve({ links: boxes, made_by: made });
		if (path.endsWith('/made-by')) return Promise.resolve(made);
		return Promise.resolve({ files: 4, tags: 2, loops: null });
	});
});

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
});

function put(props: Record<string, unknown> = {}): void {
	const host = document.createElement('div');
	document.body.appendChild(host);
	instance = mount(Probe, { target: host, props });
	flushSync();
}

async function hover(): Promise<void> {
	const link = document.querySelector('a.person');
	if (!(link instanceof HTMLElement)) throw new Error('the chip is not there');
	link.dispatchEvent(new MouseEvent('pointerenter', { bubbles: false }));
	await vi.waitFor(() => {
		flushSync();
		if (!document.querySelector('.preview')) throw new Error('no card yet');
	});
}

function counts(): Record<string, string> {
	const out: Record<string, string> = {};
	for (const one of document.querySelectorAll('.counts .count')) {
		const tab = one.closest<HTMLElement>('[data-cell]')?.dataset.cell ?? '';
		out[tab] = (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();
	}
	return out;
}

describe("the card on a person's face", () => {
	it('asks nothing until somebody rests on the face', () => {
		put();

		expect(asked).not.toHaveBeenCalled();
	});

	it('asks the one route that answers every tab, once', async () => {
		put();
		await hover();

		expect(askedFor('/related/')).toEqual(['/related/person/p-1']);
	});

	it('shows the name as a link to their page', async () => {
		put();
		await hover();

		const name = document.querySelector('.preview .name');
		if (!(name instanceof HTMLAnchorElement)) throw new Error('the name is not a link');
		expect(name.textContent?.trim()).toBe('Marisol Vane');
		expect(name.getAttribute('href')).toBe('/people/p-1');
	});

	it('draws a number per tab, each a way into that tab of their page', async () => {
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.counts')) throw new Error('no numbers yet');
		});

		expect(counts()).toMatchObject({ files: '4', tags: '2' });

		const tags = document.querySelector('.counts [data-cell="tags"] .count');
		expect(tags?.getAttribute('aria-label')).toBe('Tags: 2');
		expect(tags?.getAttribute('href')).toBe('/people/p-1?show=tags');
	});

	it('draws nothing for a nought, rather than a bare 0', async () => {
		asked.mockImplementation((path: string) =>
			Promise.resolve(
				path.startsWith('/related/') ? { files: 1, tags: 0 } : { links: [], made_by: null }
			)
		);
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.counts')) throw new Error('no numbers yet');
		});

		expect(counts().files).toBe('1');
		expect(counts()).not.toHaveProperty('tags');
	});

	it('names each tab on hover, because a glyph and a number say nothing on their own', async () => {
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.counts')) throw new Error('no numbers yet');
		});

		const seenWith = [...document.querySelectorAll('.counts .count')].find((one) =>
			(one.getAttribute('aria-label') ?? '').startsWith('Seen with')
		);
		if (!(seenWith instanceof HTMLElement)) throw new Error('there is no seen-with count');
		const wrap = seenWith.closest('.wrap');
		if (!(wrap instanceof HTMLElement)) throw new Error('the count carries no tooltip');

		wrap.dispatchEvent(new MouseEvent('pointermove', { bubbles: true }));
		await vi.waitFor(() => {
			flushSync();
			const bubble = document.querySelector('[role="tooltip"]');
			if (!bubble) throw new Error('no label yet');
			expect(bubble.textContent?.trim()).toBe('Seen with');
		});
	});

	it('draws a tab the server had no number for without inventing a nought', async () => {
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.counts')) throw new Error('no numbers yet');
		});

		expect(counts().loops).toBe('—');
	});
});

describe('which stash-boxes know this person', () => {
	it('draws one mark per box and names each of them', async () => {
		boxes = [{ box_name: 'StashDB' }, { box_name: 'PMVStash' }];
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (document.querySelectorAll('.preview .mark').length !== 2) throw new Error('no marks');
		});

		expect(
			[...document.querySelectorAll('.preview .mark')].map((one) => one.getAttribute('aria-label'))
		).toEqual(['Enriched by Stash-box: StashDB', 'Enriched by Stash-box: PMVStash']);
	});

	it('asks the same route the page asks, so the two cannot disagree', async () => {
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (askedFor('/stash-boxes/').length === 0) throw new Error('not asked yet');
		});

		expect(askedFor('/stash-boxes/')).toEqual([
			'/stash-boxes/links/person/p-1',
			'/stash-boxes/links/person/p-1'
		]);
	});

	it('says which box invented this person, in the words the page uses', async () => {
		boxes = [{ box_name: 'StashDB' }];
		made = {
			kind: 'stash_box',
			via: 'stash',
			box_id: 'b-2',
			box_name: 'PMVStash',
			box_slug: 'pmvstash'
		};
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.preview .made-by')) throw new Error('no maker yet');
		});

		const line = document.querySelector('.preview .made-by');
		expect(line?.textContent).toContain('Created by PMVStash');
		expect(line?.parentElement?.classList.contains('title')).toBe(true);
		expect(line?.previousElementSibling?.classList.contains('said')).toBe(true);
		expect(line?.querySelector('.marks')?.getAttribute('aria-label')).toBe('Created by');
		expect(document.querySelector('.preview .said .marks')?.getAttribute('aria-label')).toBe(
			'Enriched by'
		);
	});

	it('says nothing about who made a person nothing recorded it for', async () => {
		boxes = [{ box_name: 'StashDB' }];
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (document.querySelectorAll('.preview .mark').length !== 1) throw new Error('no marks');
		});

		expect(document.querySelector('.preview .made-by')).toBeNull();
	});

	it('draws nothing at all for a person no box has ever heard of', async () => {
		put();
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (askedFor('/stash-boxes/').length === 0) throw new Error('not asked yet');
		});
		flushSync();

		expect(document.querySelector('.preview .marks')).toBeNull();
	});
});

describe('a card left open while its band is re-read', () => {
	function held(): { row: { id: string; name: string } } {
		const props = $state({ row: { id: 'p-1', name: 'Marisol Vane' } });
		const host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(Probe, { target: host, props });
		flushSync();
		return props;
	}

	async function numbersDrawn(): Promise<void> {
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.counts')) throw new Error('no numbers yet');
		});
	}

	it('keeps its numbers when the row comes back for the same person', async () => {
		const props = held();
		await hover();
		await numbersDrawn();

		props.row = { id: 'p-1', name: 'Marisol Vane' };
		flushSync();

		expect(document.querySelector('.preview .bones')).toBeNull();
		expect(counts()).toMatchObject({ files: '4', tags: '2' });
		expect(askedFor('/related/')).toEqual(['/related/person/p-1']);
	});

	it('asks again, rather than sitting on bones, when the open card is handed somebody else', async () => {
		const props = held();
		await hover();
		await numbersDrawn();

		props.row = { id: 'p-2', name: 'Wren Halloway' };
		flushSync();
		await numbersDrawn();

		expect(askedFor('/related/')).toEqual(['/related/person/p-1', '/related/person/p-2']);
		expect(document.querySelector('.preview .name')?.getAttribute('href')).toBe('/people/p-2');
	});
});

describe('the same card about a photo set', () => {
	it('asks the route for THAT kind, and links the name to that page', async () => {
		put({ kind: 'photo_set', id: 's-1', name: 'Beach morning' });
		await hover();

		expect(asked.mock.calls.map((call) => String(call[0])).sort()).toEqual([
			'/photo-sets/s-1/made-by',
			'/related/photo_set/s-1'
		]);
		expect(askedFor('/stash-boxes/')).toEqual([]);

		const name = document.querySelector('.preview .name');
		if (!(name instanceof HTMLAnchorElement)) throw new Error('the name is not a link');
		expect(name.getAttribute('href')).toBe('/photo-sets/s-1');
	});

	it('says who made the set, in the words the page uses', async () => {
		made = { kind: 'sift', via: 'folder' };
		put({ kind: 'photo_set', id: 's-1', name: 'Beach morning' });
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.preview .made-by')) throw new Error('no maker yet');
		});

		expect(document.querySelector('.preview .made-by')?.textContent).toContain(
			'Created by Sift, from a folder name'
		);
	});

	it('draws a tag Sift made for a copy in the mark of the act that made the copy', async () => {
		made = { kind: 'sift', via: 'produced', act: 'compress' };
		put({ kind: 'tag', id: 't-1', name: 'Smaller' });
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.preview .made-by')) throw new Error('no maker yet');
		});

		const line = document.querySelector('.preview .made-by');
		expect(line?.textContent).toContain('Created by Sift, while compressing files');
		expect(line?.querySelector('.mark')?.getAttribute('aria-label')).toBe(
			'Created by Sift, while compressing files'
		);
	});

	it('draws that kind of page own tabs, and no tab for its own kind', async () => {
		put({ kind: 'photo_set', id: 's-1', name: 'Beach morning' });
		await hover();
		await vi.waitFor(() => {
			flushSync();
			if (!document.querySelector('.counts')) throw new Error('no numbers yet');
		});

		const tabs = Object.keys(counts());
		expect(tabs).toEqual(['files', 'people', 'tags', 'sites']);
		expect(counts().files).toBe('4');
	});
});

describe('the picture a thing is drawn as', () => {
	it("is the ENTITY's own cover address, never the file behind it", () => {
		expect(entityPicture('person', 'p-1', 'Marisol Vane').src).toBe('/api/people/p-1/cover');
		expect(entityPicture('photo_set', 's-1', 'Beach morning').src).toBe(
			'/api/photo-sets/s-1/cover'
		);
	});

	it('answers for every kind, because every chip in the file dialog asks', () => {
		expect(entityPicture('collection', 'c-1', 'Keepers').src).toBe('/api/collections/c-1/cover');
		expect(entityPicture('tag', 't-1', 'rooftop').src).toBe('/api/tags/t-1/cover');
		expect(entityPicture('tag', 't-1', 'rooftop').name).toBe('rooftop');
	});

	it('has no second address behind a cover: a site with nothing chosen shows its shipped logo or its letter', () => {
		expect(entityPicture('site', 'pf-1', 'Bramblecast').instead).toBeNull();
		expect(entityPicture('site', 'pf-2', 'Quillhaven').instead).toBeNull();
		expect(entityPicture('collection', 'c-1', 'Bramblecast').instead).toBeNull();
	});
});
