import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, Unreachable, api, setCsrfToken } from './client';
import { toldOfAChange } from './told';
import { UNREACHABLE } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';

const originalFetch = globalThis.fetch;

type FetchCall = [URL | RequestInfo, RequestInit];

function respondWith(status: number, body: unknown = {}, extra: Record<string, string> = {}) {
	const mock = vi.fn(async (): Promise<Response> =>
		status === 204
			? new Response(null, { status })
			: new Response(JSON.stringify(body), {
					status,
					headers: { 'content-type': 'application/json', ...extra }
				})
	);
	globalThis.fetch = mock as unknown as typeof fetch;
	return {
		call(index = 0): FetchCall {
			const calls = mock.mock.calls as unknown as FetchCall[];
			if (!calls[index]) throw new Error(`fetch was not called ${index + 1} time(s)`);
			return calls[index];
		},
		headers(index = 0): Record<string, string> {
			return (this.call(index)[1].headers ?? {}) as Record<string, string>;
		}
	};
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
	try {
		await promise;
	} catch (error) {
		if (error instanceof ApiError) return error;
		throw error;
	}
	throw new Error('the request was expected to fail and did not');
}

let wentTo: string[] = [];

function standingOn(path: string) {
	wentTo = [];
	vi.stubGlobal('location', {
		origin: 'http://localhost:5171',
		href: `http://localhost:5171${path}`,
		pathname: path,
		replace: (to: string) => wentTo.push(to)
	});
}

beforeEach(() => {
	setCsrfToken(null);
	standingOn('/browse');
});

afterEach(() => {
	globalThis.fetch = originalFetch;
	vi.unstubAllGlobals();
});

const ANY_PATH = '/assets';

describe('the CSRF token', () => {
	it('rides on a request that changes something', async () => {
		const fetched = respondWith(200);
		setCsrfToken('a-token');

		await api.post('/auth/logout');

		expect(fetched.headers()['x-csrf-token']).toBe('a-token');
	});

	it.each([
		['PUT', () => api.put('/settings', { body: { values: {} } })],
		['DELETE', () => api.del('/tags/t1')]
	])('rides on %s too', async (_method, ask) => {
		const fetched = respondWith(200);
		setCsrfToken('a-token');

		await ask();

		expect(fetched.headers()['x-csrf-token']).toBe('a-token');
	});

	it('stays off a plain read', async () => {
		const fetched = respondWith(200);
		setCsrfToken('a-token');

		await api.get('/auth/me');

		expect(fetched.headers()['x-csrf-token']).toBeUndefined();
	});
});

describe('the session', () => {
	it('travels with every request, and only to this origin', async () => {
		const fetched = respondWith(200);

		await api.get('/auth/me');

		expect(fetched.call()[1].credentials).toBe('same-origin');
	});

	it('goes to the API under its own prefix', async () => {
		const fetched = respondWith(200);

		await api.get('/auth/me');

		expect(String(fetched.call()[0])).toBe('http://localhost:5171/api/auth/me');
	});
});

describe('a parameter', () => {
	it('is escaped here, so no caller has to remember to', async () => {
		const fetched = respondWith(200);

		await api.get('/people', { query: { prefix: 'Quillhouse & Sons #2' } });

		expect(String(fetched.call()[0])).toBe(
			'http://localhost:5171/api/people?prefix=Quillhouse+%26+Sons+%232'
		);
	});

	it('is left out when there is nothing to say, rather than sent empty', async () => {
		const fetched = respondWith(200);

		await api.get('/people', { query: { prefix: undefined, offset: 0 } });

		expect(String(fetched.call()[0])).toBe('http://localhost:5171/api/people?offset=0');
	});

	it('sends every value of a list, as a repeated parameter', async () => {
		const fetched = respondWith(200);

		await api.get('/people', { query: { hair_color: ['BLONDE', 'RED'], limit: 24 } });

		expect(String(fetched.call()[0])).toBe(
			'http://localhost:5171/api/people?hair_color=BLONDE&hair_color=RED&limit=24'
		);
	});

	it('sends nothing at all for an empty list, which narrows nothing', async () => {
		const fetched = respondWith(200);

		await api.get('/people', { query: { hair_color: [], limit: 24 } });

		expect(String(fetched.call()[0])).toBe('http://localhost:5171/api/people?limit=24');
	});
});

describe('what a failure says', () => {
	it('says a thing was not found, and never that it was forbidden', async () => {
		respondWith(404, { detail: "Sift couldn't find that." });

		const error = await failure(api.get('/assets/01HX'));

		expect(error.status).toBe(404);
		expect(error.message).toBe("Sift couldn't find that.");

		for (const leak of ['access', 'permission', 'forbidden', 'allowed', 'yours', 'denied']) {
			expect(error.message.toLowerCase()).not.toContain(leak);
		}
	});

	it('does not read the server body into the message either', async () => {
		respondWith(404, { detail: 'asset 01HX exists but belongs to someone else' });

		const error = await failure(api.get('/assets/01HX'));

		expect(error.message).toBe("Sift couldn't find that.");
		expect(error.message).not.toContain('someone else');
	});

	it.each([
		[401, 'Sign in first.'],
		[403, "You don't have permission to do that."],
		[500, 'Something went wrong. Try again in a moment.']
	])('turns %i into a sentence', async (status, expected) => {
		respondWith(status);

		const error = await failure(api.get(ANY_PATH));

		expect(error.message).toBe(expected);
	});
});

describe('a fault in Sift itself', () => {
	const REFERENCE = '01MAVCFH6DKY83WD2J2A4WV2YS';

	it('carries the reference its log line has, and says it instead of "Try again"', async () => {
		respondWith(
			500,
			{ detail: 'Something went wrong in Sift.' },
			{ 'x-correlation-id': REFERENCE }
		);

		const error = await failure(api.get(ANY_PATH));

		expect(error.reference).toBe(REFERENCE);
		expect(error.message).toBe(`Something went wrong in Sift. Reference: ${REFERENCE}.`);
		expect(error.detail).toBe(error.message);
	});

	it('has none where the header is missing, or is not one Sift wrote', async () => {
		for (const id of [undefined, 'from-a-proxy']) {
			respondWith(500, {}, id === undefined ? {} : { 'x-correlation-id': id });

			const error = await failure(api.get(ANY_PATH));

			expect(error.reference).toBeUndefined();
			expect(error.message).toBe('Something went wrong. Try again in a moment.');
		}
	});

	it('is the only answer that has one, though every answer carries the header', async () => {
		for (const status of [404, 409, 503]) {
			respondWith(status, {}, { 'x-correlation-id': REFERENCE });

			expect((await failure(api.get(ANY_PATH))).reference, String(status)).toBeUndefined();
		}
	});

	it("leaves the server's own sentence for the person alone", async () => {
		respondWith(
			500,
			{ detail: "Sift couldn't open That key." },
			{ 'x-correlation-id': REFERENCE, 'Sift-Said': 'words' }
		);

		const error = await failure(api.get(ANY_PATH));

		expect(error.message).toBe("Sift couldn't open That key.");
		expect(error.reference).toBeUndefined();
	});
});

function noSession() {
	return respondWith(401, {}, { 'www-authenticate': 'Session' });
}

describe('a session that ended underneath somebody', () => {
	it('sends the browser to the sign-in screen', async () => {
		noSession();

		await failure(api.get('/assets'));

		expect(wentTo).toEqual(['/login']);
	});

	it('leaves a wrong credential alone, wherever it was checked', async () => {
		respondWith(401);

		await failure(api.post('/auth/login', { body: { username: 'kate', password: 'no' } }));
		await failure(api.post('/auth/password', { body: { old_password: 'a', new_password: 'b' } }));
		await failure(api.post('/vault/unlock', { body: { pin: '0000' } }));

		expect(wentTo).toEqual([]);
	});

	it('does not do it for a visitor who was never signed in', async () => {
		standingOn('/login');
		noSession();

		await failure(api.get('/auth/me'));

		expect(wentTo).toEqual([]);
	});

	it('and does not do it on the screen that creates the first account', async () => {
		standingOn('/setup');
		noSession();

		await failure(api.get('/auth/me'));

		expect(wentTo).toEqual([]);
	});

	it('and does not send an auth screen to the locked screen either', async () => {
		standingOn('/setup');
		respondWith(423, {}, { 'sift-locked': 'session' });

		await failure(api.get('/auth/me'));

		expect(wentTo).toEqual([]);
	});

	it('leaves an ordinary refusal alone', async () => {
		respondWith(403);

		await failure(api.get('/assets'));

		expect(wentTo).toEqual([]);
	});
});

describe("the server's own words", () => {
	it('are carried alongside the message, not inside it', async () => {
		respondWith(400, { detail: 'Sift is already watching that folder as part of Videos.' });

		const error = await failure(api.get('/library/roots'));

		expect(error.detail).toBe('Sift is already watching that folder as part of Videos.');
		expect(error.message).toBe('Something was wrong with that request.');
	});

	it('are the message when the server marks them as said for a person', async () => {
		const sentence = 'You have 200 Collections, the most a guest can create.';
		respondWith(409, { detail: sentence, people: ['p1'] }, { 'Sift-Said': 'words' });

		const error = await failure(api.post('/collections', { body: { name: 'x' } }));

		expect(error.message).toBe(sentence);
		expect(error.detail).toBe(sentence);
		expect(error.body).toEqual({ detail: sentence, people: ['p1'] });
	});

	it('are the message of a pace refusal, which is a whole sentence with no mark on it', async () => {
		const sentence = 'Too many requests. Try again in a moment.';
		respondWith(429, { detail: sentence });
		const error = await failure(api.post('/collections', { body: { name: 'x' } }));
		expect([error.message, error.said]).toEqual([sentence, true]);

		respondWith(429, { detail: 'too many attempts, try again later' });
		const fragment = await failure(api.post('/collections', { body: { name: 'x' } }));
		expect(fragment.message).toBe('Too many attempts. Wait a moment and try again.');
		expect(fragment.said).toBe(false);
	});

	it('but never a 404, whatever it is marked', async () => {
		respondWith(404, { detail: 'kept from you' }, { 'Sift-Said': 'words' });

		expect((await failure(api.get(ANY_PATH))).message).toBe("Sift couldn't find that.");
	});

	it('are absent when the server sent none', async () => {
		respondWith(400, { something: 'else' });

		const error = await failure(api.get(ANY_PATH));

		expect(error.detail).toBeUndefined();
	});

	it('are absent when the body is not something this app sent', async () => {
		globalThis.fetch = vi.fn(
			async () => new Response('<html>502 Bad Gateway</html>', { status: 502 })
		) as unknown as typeof fetch;

		const error = await failure(api.get(ANY_PATH));

		expect(error.detail).toBeUndefined();
		expect(error.message).toBe('Something went wrong. Try again in a moment.');
	});

	it('are not a way around what a 404 refuses to say', async () => {
		respondWith(404, { detail: 'asset 01HX exists but belongs to someone else' });

		const error = await failure(api.get('/assets/01HX'));

		expect(error.message).toBe("Sift couldn't find that.");
		expect(error.message).not.toContain('someone else');
	});
});

describe('the reply', () => {
	it('is parsed when there is one', async () => {
		respondWith(200, { id: '01HX' });
		await expect(api.get('/auth/me')).resolves.toEqual({
			id: '01HX'
		});
	});

	it('is nothing when the server sends no content', async () => {
		respondWith(204);
		await expect(api.post('/auth/logout')).resolves.toBeUndefined();
	});
});

describe('a multipart body', () => {
	it('is sent as-is, without a content-type the browser has to write itself', async () => {
		const fetched = respondWith(202, { job_id: 'j1' });
		const form = new FormData();
		form.set('file', new File([new Uint8Array([1, 2])], 'clip.png', { type: 'image/png' }));

		await api.post('/capture/import/file', { body: form });

		const [, init] = fetched.call();
		expect(init.body).toBeInstanceOf(FormData);
		expect(fetched.headers()).not.toHaveProperty('content-type');
	});

	it('still carries the CSRF token', async () => {
		const fetched = respondWith(202, {});
		setCsrfToken('a-token');

		await api.post('/capture/import/file', { body: new FormData() });

		expect(fetched.headers()['x-csrf-token']).toBe('a-token');
	});
});

describe('a request that must outlive the page', () => {
	it('is marked keepalive when asked, and is not otherwise', async () => {
		const fetched = respondWith(204);

		await api.post('/assets/a1/view', { body: { watch_ms: 5 }, keepalive: true });
		expect(fetched.call(0)[1].keepalive).toBe(true);

		await api.post('/assets/a1/view', { body: { watch_ms: 5 } });
		expect(fetched.call(1)[1].keepalive).toBeUndefined();
	});
});

describe('a server that does not answer', () => {
	it('fails with the one sentence, whatever the browser said', async () => {
		globalThis.fetch = vi.fn(async () => {
			throw new TypeError('Failed to fetch');
		}) as unknown as typeof fetch;

		const thrown = await api.get('/assets').then(
			() => null,
			(error: unknown) => error
		);

		expect(thrown).toBeInstanceOf(Unreachable);
		expect((thrown as Error).message).toBe(UNREACHABLE);
	});

	it('hands a request the caller aborted back as the abort it was', async () => {
		const stop = new AbortController();
		stop.abort();
		globalThis.fetch = vi.fn(async () => {
			throw new DOMException('The operation was aborted.', 'AbortError');
		}) as unknown as typeof fetch;

		const thrown = await api.get('/assets', { signal: stop.signal }).then(
			() => null,
			(error: unknown) => error
		);

		expect(thrown).not.toBeInstanceOf(Unreachable);
		expect((thrown as Error).name).toBe('AbortError');
	});
});

describe('a read already on its way', () => {
	it('is joined, and each caller holds its own copy of the answer', async () => {
		respondWith(200, { folders: [{ name: 'Holidays' }] });

		const [first, second] = (await Promise.all([
			api.get('/library/folders'),
			api.get('/library/folders')
		])) as { folders: { name: string }[] }[];

		expect(globalThis.fetch).toHaveBeenCalledTimes(1);
		expect(second).toEqual(first);
		second.folders[0].name = 'changed';
		expect(first.folders[0].name).toBe('Holidays');
	});

	it('is asked again once the first answer has come back', async () => {
		respondWith(200, {});

		await api.get('/library/folders');
		await api.get('/library/folders');

		expect(globalThis.fetch).toHaveBeenCalledTimes(2);
	});

	it('is never joined by a write, another address, or a read with its own way to stop', async () => {
		respondWith(200, {});

		await Promise.all([
			api.get('/tags'),
			api.get('/tags', { query: { prefix: 'a' } }),
			api.post('/tags', { body: { name: 'Coast' } }),
			api.get('/tags', { signal: new AbortController().signal })
		]);

		expect(globalThis.fetch).toHaveBeenCalledTimes(4);
	});

	it('is not joined by a read asked after this tab was told of a change', async () => {
		respondWith(200, {});

		const before = api.get('/library/folders');
		toldOfAChange();
		await Promise.all([before, api.get('/library/folders'), api.get('/library/folders')]);

		expect(globalThis.fetch).toHaveBeenCalledTimes(2);
	});

	it('hands its refusal to every caller that joined it', async () => {
		respondWith(503);

		const both = await Promise.allSettled([api.get(ANY_PATH), api.get(ANY_PATH)]);

		expect(globalThis.fetch).toHaveBeenCalledTimes(1);
		expect(both.map((one) => one.status)).toEqual(['rejected', 'rejected']);
	});
});
