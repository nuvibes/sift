/* The two verbs few screens use: a change in place, and a POST whose answer is a file. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from './client';

const originalFetch = globalThis.fetch;

function answering(reply: () => Response) {
	const mock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => reply());
	globalThis.fetch = mock as unknown as typeof fetch;
	return mock;
}

afterEach(() => {
	globalThis.fetch = originalFetch;
});

describe('the verbs of the request client', () => {
	it('sends a change in place as a PATCH carrying its body', async () => {
		const fetch = answering(
			() =>
				new Response(JSON.stringify({ id: 'r1', enabled: false }), {
					status: 200,
					headers: { 'content-type': 'application/json' }
				})
		);

		await expect(api.patch('/library/roots/r1', { body: { enabled: false } })).resolves.toEqual({
			id: 'r1',
			enabled: false
		});

		const [asked, sent] = fetch.mock.calls[0];
		expect(String(asked)).toContain('/library/roots/r1');
		expect(sent?.method).toBe('PATCH');
		expect(JSON.parse(String(sent?.body))).toEqual({ enabled: false });
	});

	it('answers the file itself for a POST whose answer is a file', async () => {
		const fetch = answering(
			() =>
				new Response('PK-made-up', { status: 200, headers: { 'content-type': 'application/zip' } })
		);

		const file = await api.postForFile('/diagnosis/report', { since: 3 });

		expect(file.type).toBe('application/zip');
		expect(await file.text()).toBe('PK-made-up');
		const [, sent] = fetch.mock.calls[0];
		expect(sent?.method).toBe('POST');
		expect(JSON.parse(String(sent?.body))).toEqual({ since: 3 });
	});
});
