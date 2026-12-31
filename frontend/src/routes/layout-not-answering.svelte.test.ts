/* The screen for a server that does not answer: what happened, under the page's one heading, and
 * the press that tries again. Said in place of an empty window, whatever is not answered. */
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		url: new URL('http://localhost/browse'),
		route: { id: '/browse' },
		state: {},
		params: {}
	}
}));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	invalidateAll: vi.fn(),
	beforeNavigate: vi.fn(),
	afterNavigate: vi.fn(),
	onNavigate: vi.fn()
}));

import { session } from '$lib/shell/session.svelte';
import { DRAW_WAIT_MS } from '$lib/shell/unreachable';
import Layout from './+layout.svelte';

const VIEWER = { id: 'u1', username: 'ada', role: 'admin', locked: false, csrf_token: 'token' };

type Answer = Response | Promise<Response>;

function json(body: unknown): Response {
	return new Response(JSON.stringify(body), { headers: { 'content-type': 'application/json' } });
}

/** A server that answers `over` as given and the rest as an empty library's does. */
function serve(over: Record<string, () => Answer>): void {
	const usual: Record<string, () => Answer> = {
		'/api/auth/me': () => json(VIEWER),
		'/api/settings': () => json({ sections: [] }),
		'/api/vault/lock': () => new Response(null, { status: 204 }),
		'/api/vault': () => json({ unlocked: false, pin_set: false })
	};
	vi.stubGlobal(
		'fetch',
		vi.fn(async (input: RequestInfo | URL) => {
			const { pathname } = new URL(String(input instanceof Request ? input.url : input));
			const said = over[pathname] ?? usual[pathname];
			return said ? said() : new Response('{}', { status: 404 });
		})
	);
}

const never = () => new Promise<Response>(() => {});

function draw(): ReturnType<typeof mount> {
	const children = createRawSnippet(() => ({ render: () => '<div class="screen"></div>' }));
	return mount(Layout, { target: document.body, props: { children } });
}

async function pass(ms: number): Promise<void> {
	flushSync();
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

const said = () => document.querySelector('h1')?.textContent?.trim() === "Sift isn't responding";
const screen = () => document.querySelector('.screen');

beforeEach(() => {
	vi.useFakeTimers();
	vi.stubGlobal(
		'WebSocket',
		class {
			close() {}
		}
	);
	session.viewer = undefined;
});

afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
	document.body.innerHTML = '';
});

it("says Sift isn't responding in one page heading, and offers to try again", async () => {
	vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('no server')));
	const shell = draw();
	await pass(0);
	// Asked again first, so one lost answer is not a server that is down.
	expect(document.querySelector('main')).toBeNull();
	await pass(3000);

	const headings = [...document.querySelectorAll('h1, h2, h3')];
	expect(headings.map((one) => [one.tagName, one.textContent?.trim()])).toEqual([
		['H1', "Sift isn't responding"]
	]);
	expect(document.querySelector('main')?.textContent).toContain("isn't responding");
	expect(document.querySelector('main button')?.textContent?.trim()).toBe('Try again');
	expect(document.querySelector('.screen')).toBeNull();
	void unmount(shell);
});

it('draws the page after one lost answer to who is signed in, and never says so', async () => {
	let asked = 0;
	serve({
		'/api/auth/me': () => {
			asked += 1;
			if (asked === 1) throw new TypeError('the connection was reset');
			return json(VIEWER);
		}
	});
	const shell = draw();
	await pass(1000);
	expect(screen()).not.toBeNull();
	expect(said()).toBe(false);
	expect(asked).toBe(2);
	void unmount(shell);
});

it('says it when the settings are never answered, and draws the page if they come late', async () => {
	let answer = (_: Response): void => {};
	serve({
		// Somebody else: the settings are read once and kept for each account.
		'/api/auth/me': () => json({ ...VIEWER, id: 'u2' }),
		'/api/settings': () => new Promise<Response>((done) => (answer = done))
	});
	const shell = draw();
	await pass(DRAW_WAIT_MS - 100);
	expect(said()).toBe(false);
	await pass(200);
	expect(said()).toBe(true);
	expect(document.querySelector('main button')?.textContent?.trim()).toBe('Try again');
	expect(screen()).toBeNull();

	answer(json({ sections: [] }));
	await pass(100);
	expect(screen()).not.toBeNull();
	expect(said()).toBe(false);
	void unmount(shell);
});

for (const path of ['/api/vault/lock', '/api/auth/me']) {
	it(`says it when ${path} is never answered, with nothing drawn`, async () => {
		serve({ [path]: never });
		const shell = draw();
		await pass(DRAW_WAIT_MS + 100);
		expect(said()).toBe(true);
		expect(screen()).toBeNull();
		void unmount(shell);
	});
}

it('says its scripts have started, whether or not the server answers', async () => {
	serve({ '/api/auth/me': never });
	const heard = vi.fn();
	document.addEventListener('sift:started', heard, { once: true });
	const shell = draw();
	await pass(0);
	expect(heard).toHaveBeenCalledOnce();
	void unmount(shell);
});
