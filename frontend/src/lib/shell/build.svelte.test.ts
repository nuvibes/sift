import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { BuildWatch } from './build.svelte';

const fetchMock = vi.fn();

function answer(body: unknown) {
	return {
		ok: true,
		status: 200,
		headers: { get: () => 'application/json' },
		json: async () => body,
		text: async () => JSON.stringify(body)
	};
}

beforeEach(() => {
	vi.stubGlobal('fetch', fetchMock);
	vi.stubGlobal('window', { location: { origin: 'http://sift.test' } });
	fetchMock.mockReset();
});

afterEach(() => vi.unstubAllGlobals());

describe('whether this window is running the client the server would serve', () => {
	it('takes the first answer as the baseline and says nothing', async () => {
		fetchMock.mockResolvedValueOnce(answer({ version: '0.1.7', build: 'aaaa' }));
		const build = new BuildWatch();

		await build.check();

		expect(build.loaded).toBe('aaaa');
		expect(build.stale).toBe(false);
	});

	it('says so once the answer changes', async () => {
		fetchMock.mockResolvedValueOnce(answer({ version: '0.1.7', build: 'aaaa' }));
		fetchMock.mockResolvedValueOnce(answer({ version: '0.1.7', build: 'bbbb' }));
		const build = new BuildWatch();

		await build.check();
		await build.check();

		expect(build.stale).toBe(true);
	});

	it('is about the BUILD and not the version, which can be the same across a rebuild', async () => {
		fetchMock.mockResolvedValueOnce(answer({ version: '0.1.7', build: 'aaaa' }));
		fetchMock.mockResolvedValueOnce(answer({ version: '0.1.7', build: 'cccc' }));
		const build = new BuildWatch();

		await build.check();
		await build.check();

		expect(build.stale).toBe(true);
	});

	it('stays quiet when the answer is unchanged, however often it is asked', async () => {
		fetchMock.mockResolvedValue(answer({ version: '0.1.7', build: 'aaaa' }));
		const build = new BuildWatch();

		for (let i = 0; i < 5; i++) await build.check();

		expect(build.stale).toBe(false);
	});

	it('ignores a server with no client built into it', async () => {
		fetchMock.mockResolvedValueOnce(answer({ version: '', build: '' }));
		fetchMock.mockResolvedValueOnce(answer({ version: '', build: '' }));
		const build = new BuildWatch();

		await build.check();
		await build.check();

		expect(build.loaded).toBeNull();
		expect(build.stale).toBe(false);
	});

	it('treats an older server that sends no build at all as nothing to say', async () => {
		fetchMock.mockResolvedValueOnce(answer({ version: '0.1.6' }));
		const build = new BuildWatch();

		await build.check();

		expect(build.loaded).toBeNull();
		expect(build.stale).toBe(false);
	});

	it('says nothing when the question could not be asked', async () => {
		fetchMock.mockResolvedValueOnce(answer({ version: '0.1.7', build: 'aaaa' }));
		fetchMock.mockRejectedValueOnce(new Error('offline'));
		const build = new BuildWatch();

		await build.check();
		await build.check();

		expect(build.stale).toBe(false);
		expect(build.loaded).toBe('aaaa');
	});
});
