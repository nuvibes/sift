/* A library folder in Hidden: not listed while Hidden is locked, and the pane says some are not. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { session } from '$lib/shell/session.svelte';

const answers = vi.hoisted(() => ({ roots: [] as unknown[], hidden: true }));

vi.mock('$lib/api/client', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/api/client')>();
	const get = vi.fn((path: string) => {
		if (path === '/library/folders') return Promise.resolve({ folders: [] });
		if (path === '/library/roots')
			return Promise.resolve({ roots: answers.roots, hidden_left_out: answers.hidden });
		return new Promise(() => {});
	});
	const never = vi.fn(() => new Promise(() => {}));
	return { ...real, api: { get, post: never, put: never, del: never } };
});
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));

const Screen = (await import('./LibraryScreen.svelte')).default;
let drawn: ReturnType<typeof mount> | undefined;

const text = () => (document.body.textContent ?? '').replace(/\s+/g, ' ');

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.replaceChildren();
	session.viewer = undefined;
});

/** The pane once its list has answered: `until` is on it. The parts under it are never answered. */
async function open(until: string): Promise<string> {
	session.viewer = { id: 'u1', username: 'one', role: 'admin' } as typeof session.viewer;
	drawn = mount(Screen, { target: document.body });
	await vi.waitFor(() => {
		flushSync();
		expect(text()).toContain(until);
	});
	return text();
}

it('says a folder is left out, and does not ask for a first one', async () => {
	answers.hidden = true;
	const words = await open(
		"Some folders aren't shown because Hidden is locked. Unlock Hidden to see all of your folders."
	);
	expect(words).not.toContain('No folders yet');
});

it('says nothing of Hidden where none is left out', async () => {
	answers.hidden = false;
	expect(await open('No folders yet')).not.toContain('Unlock Hidden');
});
