// SPDX-License-Identifier: AGPL-3.0-or-later
/* How the download of every model is said to have ended. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { toasts } from '$lib/shell/toasts.svelte';
import { modelsWatch } from './models-all.svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

beforeEach(() => {
	vi.useFakeTimers();
	vi.spyOn(toasts, 'show').mockReturnValue(1);
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
	get.mockReset();
});

async function endsAs(row: { state: string; error: string | null }): Promise<void> {
	get.mockResolvedValue({ jobs: [{ id: 'j1', progress: 0.4, note: null, ...row }] });
	modelsWatch.follow('j1');
	await vi.advanceTimersByTimeAsync(2000);
}

it('says what the models turned on once they are downloaded', async () => {
	await endsAs({ state: 'done', error: null });
	const said = 'The models are downloaded. Faces, Smart Search and Watermarks are on.';
	expect(modelsWatch.outcome).toBe(said);
	expect(toasts.show).toHaveBeenCalledExactlyOnceWith(said, { tone: 'success' });
	expect(get).toHaveBeenCalledWith('/jobs', { query: { type: 'models_all', limit: 50 } });
});

it('never says they are on when the download failed or was canceled', async () => {
	await endsAs({ state: 'failed', error: 'The disk is full.' });
	expect(modelsWatch.outcome).toBe('The disk is full.');
	await endsAs({ state: 'canceled', error: null });
	expect(modelsWatch.outcome).toBe(
		'Download canceled. What was downloaded is kept, so starting again downloads only the rest.'
	);
	expect(toasts.show).toHaveBeenLastCalledWith(modelsWatch.outcome, { tone: 'error' });
});
