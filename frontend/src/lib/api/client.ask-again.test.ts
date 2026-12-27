import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, api, onPasswordAsked } from './client';

/* A change refused until the password is given again goes through once it is, as one request. */

const originalFetch = globalThis.fetch;

const ASKS = { 'Sift-Asks': 'password' };

function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'content-type': 'application/json', ...headers }
	});
}

/* Answers in turn, the last one for every request after. */
function answers(...replies: (() => Response)[]) {
	const mock = vi.fn(async () => (replies.length > 1 ? replies.shift()! : replies[0])());
	globalThis.fetch = mock as unknown as typeof fetch;
	return mock;
}

afterEach(() => {
	globalThis.fetch = originalFetch;
	onPasswordAsked(null);
});

describe('the password asked again', () => {
	it('sends the request once more when the password was given, and answers as if asked once', async () => {
		const fetch = answers(
			() => json(403, { detail: 'Enter your password to do this.' }, ASKS),
			() => json(200, { ok: true })
		);
		const ask = vi.fn(async () => true);
		onPasswordAsked(ask);

		await expect(api.post('/auth/users/generate')).resolves.toEqual({ ok: true });
		expect(ask).toHaveBeenCalledTimes(1);
		expect(fetch).toHaveBeenCalledTimes(2);
	});

	it('refuses as before when the dialog is closed', async () => {
		answers(() => json(403, { detail: 'Enter your password to do this.' }, ASKS));
		onPasswordAsked(async () => false);

		const refused = await api.post('/auth/users/generate').catch((error: unknown) => error);
		expect(refused).toBeInstanceOf(ApiError);
		expect((refused as ApiError).status).toBe(403);
		expect((refused as ApiError).detail).toBe('Enter your password to do this.');
	});

	it('refuses as before when the dialog itself fails', async () => {
		answers(() => json(403, { detail: 'Enter your password to do this.' }, ASKS));
		onPasswordAsked(async () => {
			throw new Error('the dialog could not open');
		});

		const refused = await api.post('/auth/users/generate').catch((error: unknown) => error);
		expect(refused).toBeInstanceOf(ApiError);
		expect((refused as ApiError).detail).toBe('Enter your password to do this.');
	});

	it('asks only once, and never twice for one request', async () => {
		const fetch = answers(() => json(403, {}, ASKS));
		const ask = vi.fn(async () => true);
		onPasswordAsked(ask);

		const refused = await api.post('/auth/users/generate').catch((error: unknown) => error);
		expect((refused as ApiError).status).toBe(403);
		expect(ask).toHaveBeenCalledTimes(1);
		expect(fetch).toHaveBeenCalledTimes(2);
	});

	it('shares one dialog between requests refused together', async () => {
		let release: (given: boolean) => void = () => undefined;
		const ask = vi.fn(() => new Promise<boolean>((resolve) => (release = resolve)));
		onPasswordAsked(ask);
		const fetch = answers(
			() => json(403, {}, ASKS),
			() => json(403, {}, ASKS),
			() => json(200, {})
		);

		const both = Promise.all([api.post('/auth/users/generate'), api.put('/settings')]);
		await vi.waitFor(() => expect(ask).toHaveBeenCalledTimes(1));
		release(true);
		await both;
		expect(ask).toHaveBeenCalledTimes(1);
		expect(fetch).toHaveBeenCalledTimes(4);
	});

	it('sends a file upload whole the second time', async () => {
		const fetch = answers(
			() => json(403, {}, ASKS),
			() => json(200, {})
		);
		onPasswordAsked(async () => true);
		const form = new FormData();
		form.append('file', new Blob(['abc']), 'a.txt');

		await api.post('/auth/users/generate', { body: form });
		const second = fetch.mock.calls[1] as unknown as [URL, RequestInit];
		expect(second[1].body).toBe(form);
		expect((second[1].body as FormData).get('file')).toBeInstanceOf(Blob);
	});

	it('never asks about the request that gives the password', async () => {
		answers(() => json(403, {}, ASKS));
		const ask = vi.fn(async () => true);
		onPasswordAsked(ask);

		await expect(api.post('/auth/again', { body: { password: 'x' } })).rejects.toBeInstanceOf(
			ApiError
		);
		expect(ask).not.toHaveBeenCalled();
	});

	it('leaves a plain 403 alone, and refuses with nobody to ask', async () => {
		const ask = vi.fn(async () => true);
		answers(() => json(403, {}));
		onPasswordAsked(ask);
		await expect(api.post('/auth/users/generate')).rejects.toBeInstanceOf(ApiError);
		expect(ask).not.toHaveBeenCalled();

		onPasswordAsked(null);
		answers(() => json(403, {}, ASKS));
		await expect(api.post('/auth/users/generate')).rejects.toBeInstanceOf(ApiError);
	});
});

describe('a sign-in that asks for a code', () => {
	it('carries the ask on the refusal', async () => {
		answers(() => json(401, { detail: 'Enter the code from your app.' }, { 'Sift-Code': 'asked' }));
		const refused = (await api
			.post('/auth/login', { body: {} })
			.catch((error: unknown) => error)) as ApiError;
		expect(refused.codeAsked).toBe(true);
		expect(refused.detail).toBe('Enter the code from your app.');

		answers(() => json(401, {}));
		const plain = (await api
			.post('/auth/login', { body: {} })
			.catch((error: unknown) => error)) as ApiError;
		expect(plain.codeAsked).toBe(false);
	});
});
