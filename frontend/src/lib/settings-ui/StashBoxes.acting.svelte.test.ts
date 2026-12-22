/* Acting on the stash-box list: adding one, testing it, replacing its key, deleting it, and the
 * search by name with what it draws of each answer. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { api } from '$lib/api/client';
import StashBoxes from './StashBoxes.svelte';
import { KNOWN_BOXES } from './stash-boxes.svelte';

const A_BOX = {
	id: 'b1',
	name: 'Box One',
	endpoint: 'https://box.example.test/graphql',
	enabled: true,
	has_key: true,
	key_ready: true,
	route: null,
	sites_are: 'site',
	requests_per_minute: 240
};

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
let lookUp: () => Promise<unknown>;

async function settle(times = 6) {
	for (let round = 0; round < times; round += 1) {
		await Promise.resolve();
		flushSync();
	}
}

async function shown(boxes: unknown[] = [A_BOX]): Promise<HTMLElement> {
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path.startsWith('/tunnels')) return [] as never;
		if (path.startsWith('/stash-boxes/look-up')) return (await lookUp()) as never;
		return { boxes } as never;
	});
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(StashBoxes, { target: host }) as Record<string, unknown>;
	await settle();
	return host;
}

/** The form under this title. */
function form(title: string): HTMLFormElement {
	const found = [...document.querySelectorAll('form')].find(
		(one) => one.querySelector('h3')?.textContent?.trim() === title
	);
	if (!found) throw new Error(`no form called ${title}`);
	return found;
}

async function type(box: HTMLInputElement, text: string) {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await settle(1);
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();

async function submit(one: HTMLFormElement) {
	one.requestSubmit();
	await settle();
}

async function pressInMenu(row: string) {
	(host.querySelector('button[aria-label="More for Box One"]') as HTMLButtonElement).click();
	await vi.waitFor(() =>
		expect([...document.querySelectorAll('[role="menuitem"]')].map(words)).toContain(row)
	);
	[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
		.find((one) => words(one) === row)
		?.click();
	await settle();
}

beforeEach(() => {
	vi.restoreAllMocks();
	lookUp = async () => ({ answers: [] });
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

describe('adding a stash-box', () => {
	it('starts from a tested one, sends the typed key, and empties the form once it is added', async () => {
		await shown([]);
		const post = vi.spyOn(api, 'post').mockResolvedValue({} as never);
		const adding = form('Add a stash-box');
		const known = KNOWN_BOXES[0];

		[...adding.querySelectorAll('button')].find((one) => words(one) === known.name)?.click();
		await settle(1);
		const [name, endpoint, key] = [...adding.querySelectorAll('input')];
		expect(name.value).toBe(known.name);
		expect(endpoint.value).toBe(known.endpoint);
		await type(key, '  secret-key  ');
		await submit(adding);

		expect(post).toHaveBeenCalledWith('/stash-boxes', {
			body: { name: known.name, endpoint: known.endpoint, api_key: 'secret-key' }
		});
		expect(name.value).toBe('');
		expect(key.value).toBe('');
	});

	it('sends no key when none was typed', async () => {
		await shown([]);
		const post = vi.spyOn(api, 'post').mockResolvedValue({} as never);
		const adding = form('Add a stash-box');
		const [name, endpoint] = [...adding.querySelectorAll('input')];

		await type(name, 'Box Two');
		await type(endpoint, 'https://two.example.test/graphql');
		await submit(adding);

		expect(post).toHaveBeenCalledWith('/stash-boxes', {
			body: { name: 'Box Two', endpoint: 'https://two.example.test/graphql', api_key: null }
		});
	});

	it('keeps what was typed and says why when it is refused', async () => {
		await shown([]);
		vi.spyOn(api, 'post').mockRejectedValue(new Error('down'));
		const adding = form('Add a stash-box');
		const [name, endpoint] = [...adding.querySelectorAll('input')];
		await type(name, 'Box Two');
		await type(endpoint, 'https://two.example.test/graphql');

		await submit(adding);

		expect(name.value).toBe('Box Two');
		expect(adding.textContent).toContain("Sift couldn't be reached");
	});

	it('sends nothing without a name and an address', async () => {
		await shown([]);
		const post = vi.spyOn(api, 'post');

		await submit(form('Add a stash-box'));

		expect(post).not.toHaveBeenCalled();
	});
});

describe("a box's own menu", () => {
	it('Test says Connected when the box answers', async () => {
		await shown();
		const post = vi.spyOn(api, 'post').mockResolvedValue({ ok: true } as never);

		await pressInMenu('Test');

		expect(post).toHaveBeenCalledWith('/stash-boxes/b1/check');
		await vi.waitFor(() => expect(host.textContent).toContain('Connected'));
	});

	it("Test says the box's problem when it does not", async () => {
		await shown();
		vi.spyOn(api, 'post').mockResolvedValue({
			ok: false,
			problem: 'The key was refused.'
		} as never);

		await pressInMenu('Test');

		await vi.waitFor(() => expect(host.textContent).toContain('The key was refused.'));
		expect(host.textContent).not.toContain('Connected');
	});

	it('Edit key opens a form for the new key and sends it', async () => {
		await shown();
		const put = vi.spyOn(api, 'put').mockResolvedValue({} as never);

		await pressInMenu('Edit key');
		const replacing = form('New key for Box One');
		await type(replacing.querySelector('input') as HTMLInputElement, ' new-key ');
		await submit(replacing);

		expect(put).toHaveBeenCalledWith('/stash-boxes/b1/key', { body: { api_key: 'new-key' } });
		expect(() => form('New key for Box One')).toThrow();
	});

	it('Delete asks first, then deletes the box', async () => {
		await shown();
		const del = vi.spyOn(api, 'del').mockResolvedValue({} as never);

		await pressInMenu('Delete');
		const confirm = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
			(one) => words(one) === 'Delete stash-box'
		);
		expect(document.body.textContent).toContain('Delete Box One?');
		confirm?.click();
		await settle();

		expect(del).toHaveBeenCalledWith('/stash-boxes/b1');
	});
});

describe('the search by name', () => {
	const record = (over: Record<string, unknown> = {}) => ({
		remote_id: 'r1',
		name: 'Ada Byron',
		disambiguation: null,
		image_url: null,
		file_count: null,
		fields: {},
		...over
	});

	async function search(term = 'ada') {
		const looking = form('Search by name');
		await type(looking.querySelector('input') as HTMLInputElement, term);
		await submit(looking);
	}

	it('draws each answer under its box, with the details worth seeing', async () => {
		lookUp = async () => ({
			answers: [
				{
					box_id: 'b1',
					box_name: 'Box One',
					fresh: true,
					problem: null,
					records: [
						record({
							disambiguation: 'painter',
							image_url: 'https://img.example.test/a.jpg',
							file_count: 1200,
							fields: { country: 'Wales', birth_date: '1815-12-10', hair_color: 7 }
						})
					]
				},
				{ box_id: 'b2', box_name: 'Box Two', fresh: false, problem: null, records: [] },
				{
					box_id: 'b3',
					box_name: 'Box Three',
					fresh: true,
					problem: 'Box Three is down.',
					records: []
				}
			]
		});
		await shown();

		await search(' ada ');

		expect(vi.mocked(api.get)).toHaveBeenCalledWith('/stash-boxes/look-up', {
			query: { term: 'ada' }
		});
		const text = host.textContent ?? '';
		expect(text).toContain('Ada Byron');
		expect(text).toContain('(painter)');
		expect(text).toContain('Wales \u00b7 1815-12-10');
		expect(text).toContain('1,200 files');
		expect(host.querySelector('.found img')?.getAttribute('src')).toBe(
			'https://img.example.test/a.jpg'
		);
		expect(text).toContain('from an earlier search');
		expect(text).toContain('No results for that name.');
		expect(text).toContain('Box Three is down.');
	});

	it('says so when the boxes cannot be searched', async () => {
		lookUp = async () => {
			throw new Error('down');
		};
		await shown();

		await search();

		expect(host.textContent).toContain(
			"Couldn't search the stash-boxes. Check that at least one is turned on."
		);
	});

	it('asks nothing for an empty box', async () => {
		await shown();

		await search('   ');

		expect(vi.mocked(api.get).mock.calls.some(([path]) => String(path).includes('look-up'))).toBe(
			false
		);
	});
});

describe('how a box files its creators', () => {
	it('says a box that files them as studios searches for a person among them', async () => {
		await shown([{ ...A_BOX, sites_are: 'person' }]);

		expect(host.textContent).toContain(
			'On Box One the creators are filed as studios, so Sift searches for a person among them.'
		);
	});
});

it("keeps another stash-box's half-typed key when the last one's is saved", async () => {
	await shown([A_BOX, { ...A_BOX, id: 'b2', name: 'Box Two' }]);
	let saved: (answer: unknown) => void = () => {};
	const waiting = () => new Promise((land: (answer: unknown) => void) => (saved = land));
	vi.spyOn(api, 'put').mockImplementation(waiting as never);
	vi.spyOn(api, 'post').mockImplementation(waiting as never);
	await pressInMenu('Edit key');
	await type(form('New key for Box One').querySelector('input')!, 'first-key');
	await submit(form('New key for Box One'));

	host.querySelector<HTMLButtonElement>('button[aria-label="More for Box Two"]')!.click();
	await settle();
	[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')]
		.filter((one) => words(one) === 'Edit key')
		.at(-1)!
		.click();
	await settle();
	await type(form('New key for Box Two').querySelector('input')!, 'half-typed');
	saved({});
	await settle(12);
	expect(form('New key for Box Two').querySelector('input')!.value).toBe('half-typed');
});
