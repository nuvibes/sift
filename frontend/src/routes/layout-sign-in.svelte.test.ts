import { createRawSnippet, flushSync, mount, tick, unmount } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

vi.mock('$app/state', () => {
	const page = $state({
		url: new URL('http://localhost/login'),
		route: { id: '/login' as string | null },
		state: {} as Record<string, unknown>,
		params: {} as Record<string, string>
	});
	return {
		page,
		navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
	};
});

vi.mock('$app/navigation', async () => {
	const { page } = (await import('$app/state')) as unknown as {
		page: { url: URL; route: { id: string | null } };
	};
	const land = async (to: string) => {
		const url = new URL(to, 'http://localhost');
		page.url = url;
		page.route = { id: url.pathname };
	};
	return {
		goto: vi.fn(land),
		pushState: vi.fn(),
		replaceState: vi.fn(),
		invalidateAll: vi.fn(async () => {}),
		beforeNavigate: vi.fn(),
		afterNavigate: vi.fn(),
		onNavigate: vi.fn()
	};
});

import { goto } from '$app/navigation';
import { page } from '$app/state';
import { fetchSettings } from '$lib/settings-ui/settings';
import { session, type Viewer } from '$lib/shell/session.svelte';
import Layout from './+layout.svelte';

const VIEWER = {
	id: 'user-1',
	username: 'admin',
	role: 'admin',
	locked: false,
	secrets_locked: false,
	csrf_token: 'token'
} as unknown as Viewer;

let signedIn = false;
let asked: string[] = [];
let opened = 0;

function answer(path: string): Response {
	const json = (body: unknown, status = 200) =>
		new Response(JSON.stringify(body), {
			status,
			headers: { 'content-type': 'application/json' }
		});
	if (path === '/api/auth/me') return signedIn ? json(VIEWER) : json({ detail: 'no' }, 401);
	if (path === '/api/auth/status') return json({ needs_setup: false });
	if (path === '/api/settings') return json({ sections: [] });
	if (path === '/api/vault') return json({ unlocked: false, pin_set: false });
	if (path === '/api/live') return json({ marker: 'm1', about: [] });
	if (path === '/api/performance/benchmark')
		return json({ state: 'none', job_id: null, said: null, measured: true, held: null });
	return json({}, 404);
}

class StillSocket {
	onopen: (() => void) | null = null;
	onmessage: ((event: MessageEvent) => void) | null = null;
	onclose: ((event: CloseEvent) => void) | null = null;
	constructor() {
		opened += 1;
		setTimeout(() => this.onopen?.(), 0);
	}
	close() {}
}

beforeEach(() => {
	signedIn = false;
	session.viewer = undefined;
	asked = [];
	opened = 0;
	vi.stubGlobal(
		'fetch',
		vi.fn(async (input: RequestInfo | URL) => {
			const url = new URL(String(input instanceof Request ? input.url : input));
			asked.push(url.pathname);
			return answer(url.pathname);
		})
	);
	vi.stubGlobal('WebSocket', StillSocket);
});

afterEach(() => {
	vi.unstubAllGlobals();
});

async function settle(rounds = 40) {
	for (let i = 0; i < rounds; i++) {
		flushSync();
		await tick();
		await new Promise((resolve) => setTimeout(resolve, 5));
	}
}

it('asks the settings, the benchmark and the live mark once each after a sign-in', async () => {
	const children = createRawSnippet(() => ({
		render: () => '<div></div>',
		setup: () => {
			if (page.url.pathname === '/browse') void fetchSettings();
		}
	}));
	const shell = mount(Layout, { target: document.body, props: { children } });
	flushSync();
	expect(asked).toEqual(expect.arrayContaining(['/api/auth/me', '/api/auth/status']));
	await settle();
	asked = [];

	signedIn = true;
	session.adopt(VIEWER);
	await goto('/browse');
	await settle(40);
	window.dispatchEvent(new Event('focus'));
	const once = ['/api/settings', '/api/performance/benchmark', '/api/live', '/api/jobs/glance'];
	await vi.waitFor(() => expect(asked).toEqual(expect.arrayContaining(once)));
	await settle(40);

	const counts = new Map<string, number>();
	for (const path of asked) counts.set(path, (counts.get(path) ?? 0) + 1);
	for (const path of once) {
		expect(counts.get(path), path).toBe(1);
	}
	expect([...counts].filter(([, times]) => times > 1)).toEqual([]);
	unmount(shell);
});

it.each(['/connect', '/start', '/library-location'])(
	'asks nothing at %s, where no server is running yet',
	async (where) => {
		await goto(where);
		const children = createRawSnippet(() => ({ render: () => '<p class="page">here</p>' }));
		const shell = mount(Layout, { target: document.body, props: { children } });
		await settle();
		window.dispatchEvent(new Event('focus'));
		await settle();

		expect(asked).toEqual([]);
		expect(opened).toBe(0);
		expect(document.querySelector('.page')?.textContent).toBe('here');
		unmount(shell);
	}
);
