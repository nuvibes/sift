import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, fetchInSession, setCsrfToken } from './client';

/*
 * GIVING THE PASSWORD AGAIN MOVES THE SESSION TO A NEW TOKEN. The cookie changes, the old one is
 * dead immediately, and the new CSRF token comes in the `Sift-Csrf` header. A request already on its
 * way with the old cookie is answered 401; it is asked once more with the new token rather than
 * sending the page to the sign-in screen. Safe for a write: a 401 means the server did nothing.
 */

const originalFetch = globalThis.fetch;

let wentTo: string[] = [];

beforeEach(() => {
	wentTo = [];
	setCsrfToken('old-token');
	vi.stubGlobal('location', {
		origin: 'http://localhost:5171',
		href: 'http://localhost:5171/browse',
		pathname: '/browse',
		replace: (to: string) => wentTo.push(to)
	});
});

afterEach(() => {
	globalThis.fetch = originalFetch;
	vi.unstubAllGlobals();
});

function answer(status: number, headers: Record<string, string> = {}): Response {
	return status === 204
		? new Response(null, { status, headers })
		: new Response('{}', { status, headers: { 'content-type': 'application/json', ...headers } });
}

/** The session-ended 401, which is the one that sends a page to the sign-in screen. */
const SIGNED_OUT = { 'www-authenticate': 'Session' };

interface Held {
	address: string;
	token: string | undefined;
	answer: (response: Response) => void;
}

/** A fetch whose every answer is given by the test, in the order the test chooses. */
function heldFetch(): Held[] {
	const held: Held[] = [];
	globalThis.fetch = vi.fn(
		(input: URL | RequestInfo, init?: RequestInit) =>
			new Promise<Response>((answer) => {
				held.push({
					address: String(input),
					token: (init?.headers as Record<string, string> | undefined)?.['x-csrf-token'],
					answer
				});
			})
	) as unknown as typeof fetch;
	return held;
}

async function asked(held: Held[], count: number): Promise<void> {
	await vi.waitFor(() => expect(held.length).toBe(count));
}

describe('the new CSRF token', () => {
	it('is taken from any answer that carries it, a refusal included', async () => {
		const held = heldFetch();

		const refused = api.post('/auth/again', { body: { password: 'wrong' } }).catch(() => null);
		await asked(held, 1);
		held[0].answer(answer(403, { 'Sift-Csrf': 'new-token' }));
		await refused;

		const next = api.post('/tags', { body: {} });
		await asked(held, 2);
		expect(held[1].token).toBe('new-token');
		held[1].answer(answer(200));
		await next;
	});
});

describe('a request sent before the session moved', () => {
	it('is asked once more with the new token when its 401 comes after the move', async () => {
		const held = heldFetch();

		const write = api.post('/tags', { body: { name: 'x' } });
		await asked(held, 1);
		const again = api.post('/auth/again', { body: { password: 'right' } });
		await asked(held, 2);

		held[1].answer(answer(204, { 'Sift-Csrf': 'new-token' }));
		await again;
		held[0].answer(answer(401, SIGNED_OUT));

		await asked(held, 3);
		expect(held[2].address).toContain('/api/tags');
		expect(held[2].token).toBe('new-token');
		held[2].answer(answer(200));

		await expect(write).resolves.toEqual({});
		expect(wentTo).toEqual([]);
	});

	it('waits for the answer that moves it when its own 401 arrives first', async () => {
		const held = heldFetch();

		const read = api.get('/assets');
		await asked(held, 1);
		const again = api.post('/auth/again', { body: { password: 'right' } });
		await asked(held, 2);

		held[0].answer(answer(401, SIGNED_OUT));
		await Promise.resolve();
		held[1].answer(answer(204, { 'Sift-Csrf': 'new-token' }));
		await again;

		await asked(held, 3);
		held[2].answer(answer(200));
		await expect(read).resolves.toEqual({});
		expect(wentTo).toEqual([]);
	});

	it('is asked only once, then treated as signed out as before', async () => {
		const held = heldFetch();

		const write = api.post('/tags', { body: {} }).catch(() => 'refused');
		await asked(held, 1);
		const again = api.post('/auth/again', { body: { password: 'right' } });
		await asked(held, 2);
		held[1].answer(answer(204, { 'Sift-Csrf': 'new-token' }));
		await again;
		held[0].answer(answer(401, SIGNED_OUT));

		await asked(held, 3);
		held[2].answer(answer(401, SIGNED_OUT));

		await expect(write).resolves.toBe('refused');
		expect(held).toHaveLength(3);
		expect(wentTo).toEqual(['/login']);
	});

	it('is not asked again when the session did not move', async () => {
		const held = heldFetch();

		const read = api.get('/assets').catch(() => 'refused');
		await asked(held, 1);
		held[0].answer(answer(401, SIGNED_OUT));

		await expect(read).resolves.toBe('refused');
		expect(held).toHaveLength(1);
		expect(wentTo).toEqual(['/login']);
	});
});

describe('a read that does not go through the client', () => {
	it('is asked once more when its 401 met a session that moved', async () => {
		const held = heldFetch();

		const read = fetchInSession('/api/assets/a1/stream', { method: 'HEAD' });
		await asked(held, 1);
		const again = api.post('/auth/again', { body: { password: 'right' } });
		await asked(held, 2);
		held[1].answer(answer(204, { 'Sift-Csrf': 'new-token' }));
		await again;
		held[0].answer(answer(401));

		await asked(held, 3);
		expect(held[2].address).toBe('/api/assets/a1/stream');
		held[2].answer(answer(200));
		expect((await read).status).toBe(200);
	});

	it('hands back the 401 when nothing moved', async () => {
		const held = heldFetch();

		const read = fetchInSession('/api/assets/a1/stream');
		await asked(held, 1);
		held[0].answer(answer(401));

		expect((await read).status).toBe(401);
		expect(held).toHaveLength(1);
	});
});
