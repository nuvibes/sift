/* Adding a library folder, and the one thing about it that is not obvious. */

import { afterEach, expect, describe, it, vi } from 'vitest';
import { flushSync, tick } from 'svelte';

import { Library } from './library.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';

const originalFetch = globalThis.fetch;

afterEach(() => {
	globalThis.fetch = originalFetch;
	session.viewer = undefined;
});

/** Sign a viewer in with one role, which is all `load` reads of the session. */
function signedInAs(role: 'admin' | 'guest') {
	session.viewer = { role } as Viewer;
}

/** The addresses asked, in order, without their origin or query. */
function asked(mock: ReturnType<typeof vi.fn>): string[] {
	return mock.mock.calls.map(([url]) => new URL(String(url), 'http://sift.test').pathname);
}

/** The body of the one POST that was made. Fails loudly rather than returning undefined. */
function sentBody(mock: ReturnType<typeof vi.fn>): Record<string, unknown> {
	const call = mock.mock.calls.find(([, init]) => (init as RequestInit)?.method === 'POST');
	if (!call) throw new Error('no POST was made');
	return JSON.parse(String((call[1] as RequestInit).body));
}

function accepting() {
	const mock = vi.fn(
		async () =>
			new Response(JSON.stringify({ roots: [], folders: [], tree: [] }), {
				status: 200,
				headers: { 'content-type': 'application/json' }
			})
	);
	globalThis.fetch = mock as unknown as typeof fetch;
	return mock;
}

describe('adding a library folder', () => {
	it('never asks for it to be left unread: every add is read', async () => {
		const fetched = accepting();

		await new Library().addRoot('/media/photos');

		expect(sentBody(fetched)).toEqual({ abs_path: '/media/photos' });
	});

	it('is left unread for what is set on it first, then read when asked', async () => {
		const sent: string[] = [];
		const pathOf = (url: RequestInfo | URL) => new URL(String(url), 'http://sift').pathname;
		globalThis.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
			if (init?.method === 'POST') sent.push(`${pathOf(url)} ${String(init.body ?? '')}`.trim());
			const body = { id: 'r9', roots: [], folders: [], tree: [] };
			return new Response(JSON.stringify(body), {
				status: 200,
				headers: { 'content-type': 'application/json' }
			});
		}) as unknown as typeof fetch;
		const library = new Library();

		expect(await library.addRootUnread('/media/photos')).toEqual({ id: 'r9' });
		expect(sent).toEqual(['/api/library/roots {"abs_path":"/media/photos","scan":false}']);

		await library.readRoot('r9', '/media/photos');
		expect(sent[1]).toBe('/api/library/roots/r9/rescan');
		expect(toasts.items.at(-1)?.message ?? '').toContain('Sift is reading photos');
	});
});

describe('a share that takes its time to answer', () => {
	const share = (id: string, more: object = {}) => ({ id, kind: 'nas', reachable: null, ...more });
	const answer = (body: object) =>
		new Response(JSON.stringify(body), {
			status: 200,
			headers: { 'content-type': 'application/json' }
		});

	/** The list answers now, each reading that waits for the shares when the test says. */
	function slowShares(roots: () => object[]) {
		const waiting: ((roots: object[] | null) => void)[] = [];
		globalThis.fetch = vi.fn((url: RequestInfo | URL) => {
			const at = new URL(String(url), 'http://sift.test');
			if (at.pathname !== '/api/library/roots') return Promise.resolve(answer({ folders: [] }));
			if (at.searchParams.get('wait') === 'false') {
				return Promise.resolve(answer({ roots: roots() }));
			}
			return new Promise<Response>((done, refuse) =>
				waiting.push((heard) =>
					heard ? done(answer({ roots: heard })) : refuse(new Error('gone'))
				)
			);
		}) as unknown as typeof fetch;
		return waiting;
	}
	const said = (library: Library) => library.roots.map((one) => [one.id, one.reachable]);

	it('has its row immediately, and its answer on that row after', async () => {
		signedInAs('admin');
		const waiting = slowShares(() => [share('r1'), { id: 'r2', kind: 'local', reachable: true }]);
		const library = new Library();
		await library.load();
		expect([library.loading, said(library)]).toEqual([
			false,
			[
				['r1', null],
				['r2', true]
			]
		]);

		const cannot_write = 'Not here.';
		waiting[0]([share('r1', { reachable: false, presence: 'silent', cannot_write })]);
		await vi.waitFor(() => expect(library.roots[0].reachable).toBe(false));
		expect(library.roots[0].presence).toBe('silent');
		expect(library.roots[0].cannot_write).toBe(cannot_write);
		expect(said(library)[1]).toEqual(['r2', true]);
	});

	it('keeps what it said while it is asked again, and when the asking fails', async () => {
		signedInAs('admin');
		const waiting = slowShares(() => [share('r1')]);
		const library = new Library();
		await library.load();
		waiting[0]([share('r1', { reachable: true, presence: 'here' })]);
		await vi.waitFor(() => expect(library.roots[0].reachable).toBe(true));

		await library.load();
		expect(said(library)).toEqual([['r1', true]]);
		await vi.waitFor(() => expect(waiting).toHaveLength(2));
		waiting[1](null);
		await tick();
		expect(said(library)).toEqual([['r1', true]]);
	});

	it('asks no share where the list has none', async () => {
		signedInAs('admin');
		const waiting = slowShares(() => [{ id: 'r2', kind: 'local', reachable: true }]);
		await new Library().load();
		expect(waiting).toHaveLength(0);
	});
});

describe('reading the library from an effect', () => {
	/* THE REQUEST STORM, GUARDED AT THE STORE. `load` reads `roots` and `folders` to decide
	 * whether the screen has anything to show, and then writes both of them. */
	it('does not re-trigger the effect it was called from', async () => {
		const fetching = accepting();
		signedInAs('admin');
		const library = new Library();

		const stop = $effect.root(() => {
			$effect(() => {
				void library.load();
			});
		});
		flushSync();
		// Long enough for the two requests to land and write their answers back.
		for (let round = 0; round < 8; round += 1) {
			await tick();
			await Promise.resolve();
		}
		flushSync();
		await tick();

		// One pass is two reads: the tree, then the roots.
		expect(fetching.mock.calls.length).toBe(2);
		stop();
	});
});

describe('what adding a folder says out loud', () => {
	it('says it is reading the folder', async () => {
		accepting();
		const library = new Library();

		await library.addRoot('D:\\media\\Holiday');

		expect(toasts.items.at(-1)?.message ?? '').toContain('Sift is reading Holiday');
	});

	/* THE FIRST FOLDER ON A DEVICE NEVER MEASURED IS NOT READ YET: the benchmark it queued goes
	 * first, so the toast says the server's sentence for that wait, the one the wall says too. */
	it('says the folder waits for the benchmark when the benchmark holds it', async () => {
		const held =
			'Your folder is added, and its files appear once this device has been benchmarked.';
		globalThis.fetch = vi.fn(async (url: RequestInfo | URL) => {
			const body = String(url).includes('/performance/benchmark')
				? { state: 'running', job_id: 'job-1', said: 'Benchmarking', measured: false, held }
				: { roots: [], folders: [], tree: [] };
			return new Response(JSON.stringify(body), {
				status: 200,
				headers: { 'content-type': 'application/json' }
			});
		}) as unknown as typeof fetch;

		await new Library().addRoot('D:\\media\\Holiday');

		expect(toasts.items.at(-1)?.message ?? '').toBe(held.replace(/\.$/, ''));
	});
});

describe('what a guest asks when the library is read', () => {
	/* THE ROOTS ARE AN ADMIN'S QUESTION. The route answers an admin alone, so a guest's browser
	 * asking it is a refusal in the log and the console on every visit to Browse. */
	it('reads the folder tree and never the roots for a guest', async () => {
		const fetching = accepting();
		signedInAs('guest');
		const library = new Library();

		await library.load();

		expect(asked(fetching)).toEqual(['/api/library/folders']);
		expect(library.canManage).toBe(false);
		expect(library.roots).toEqual([]);
		expect(library.loading).toBe(false);
	});

	it('and reads both for an admin', async () => {
		const fetching = accepting();
		signedInAs('admin');
		const library = new Library();

		await library.load();

		expect(asked(fetching)).toEqual(['/api/library/folders', '/api/library/roots']);
		expect(library.canManage).toBe(true);
	});
});

describe('reading the library again', () => {
	/* The screen draws a skeleton while `loading` is true, and whatever stands inside the screen
	 * is made again when it comes back. */
	it('is loading until the first answer and not again, even with no folder yet', async () => {
		accepting();
		signedInAs('admin');
		const library = new Library();
		expect(library.loading).toBe(true);
		await library.load();
		expect(library.loading).toBe(false);

		const during: boolean[] = [];
		const stop = $effect.root(() => {
			$effect(() => {
				during.push(library.loading);
			});
		});
		flushSync();
		await library.load();
		flushSync();
		stop();

		expect(during).toEqual([false]);
	});
});
