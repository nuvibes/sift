// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each press about reading watermarks asks of the server. */
import { expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
	get: vi.fn(async () => ({ ready: true })),
	post: vi.fn(async () => ({ job_id: 'j1' })),
	del: vi.fn(async () => ({ removed: 3 }))
}));
vi.mock('$lib/api/client', () => ({ api: mocks }));

import { fetchWatermarkModels, forgetWatermarkReads, watermarkStatus } from './watermarks.svelte';

it('asks how reading stands', async () => {
	expect(await watermarkStatus()).toEqual({ ready: true });
	expect(mocks.get).toHaveBeenCalledWith('/watermarks/status');
});

it('downloads the models, and downloads them over again only when asked to', async () => {
	expect(await fetchWatermarkModels()).toEqual({ job_id: 'j1' });
	await fetchWatermarkModels(true);
	expect(mocks.post.mock.calls).toEqual([
		['/watermarks/models/fetch', {}],
		['/watermarks/models/fetch', { query: { again: true } }]
	]);
});

it('throws away what was read, and answers with how much', async () => {
	expect(await forgetWatermarkReads()).toEqual({ removed: 3 });
	expect(mocks.del).toHaveBeenCalledWith('/watermarks/reads');
});
