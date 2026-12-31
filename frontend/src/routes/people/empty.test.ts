/* The People page before anybody is added: one sentence, and one Add person. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Wall from './+page.svelte';
import { people } from '$lib/people/people.svelte';
import { session } from '$lib/shell/session.svelte';

const server = vi.hoisted(() => ({ names: [] as string[] }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) =>
			path === '/people'
				? {
						items: server.names.map((name) => ({ id: name, name, asset_count: 1, counts: {} })),
						total: server.names.length,
						limit: 50,
						offset: 0
					}
				: { items: [], total: 0, limit: 50, offset: 0 }
		),
		post: vi.fn(async () => undefined),
		put: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { state: {}, url: new URL('http://localhost/people') }
}));

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	host.remove();
	session.viewer = undefined;
});

async function open(names: string[]): Promise<void> {
	server.names = names;
	people.forget();
	session.viewer = { id: 'u1', username: 'admin', role: 'admin' } as typeof session.viewer;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Wall, { target: host });
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
	}
	flushSync();
}

const adds = () =>
	[...host.querySelectorAll('button')].filter((one) =>
		one.textContent?.trim().endsWith('Add Person')
	);

it('says how to add somebody, over the one Add person', async () => {
	await open([]);
	expect(host.querySelector('.empty')?.textContent).toContain(
		'Add the people in your files to see every file each of them is on. Use Add Person, then select files in Browse and add them to that Person.'
	);
	expect(adds()).toHaveLength(1);
	expect(adds()[0].closest('.empty')).not.toBeNull();
});

it('keeps Add person in the head once somebody is here', async () => {
	await open(['ash']);
	expect(adds()).toHaveLength(1);
	expect(adds()[0].closest('.empty')).toBeNull();
});
