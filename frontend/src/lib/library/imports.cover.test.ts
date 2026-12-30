/* The queue for an account that may not read it, and the one read made once the queue is quiet. */
import { glanceOf, passOf, record } from '$lib/jobs/testing-records';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import type { JobsPage } from '$lib/jobs/family';
import { Imports, SETTLE_MS } from './imports.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

beforeEach(() => void vi.useFakeTimers());

afterEach(() => {
	vi.useRealTimers();
	vi.resetAllMocks();
});

/** A page with one pass that still has work waiting and nothing outstanding. */
const quiet = {
	jobs: [{ id: 'j1', parent_id: null, type: 'import', state: 'running', run_after: null }],
	importing: { files: 1, asset_id: null, name: null },
	families: { identify: passOf('Identify', record({ left: { on_request: 3 } })) }
} as unknown as JobsPage;

describe('an account that may not read the queue', () => {
	it.each([401, 403])(
		'is told so on a %i, with nothing left counted, and not asked again',
		async (status) => {
			mocks.get.mockResolvedValueOnce(quiet);
			const imports = new Imports();
			await imports.refresh(false);
			imports.told(glanceOf({ password_wanted: 2, working: 1, importing: quiet.importing }));
			expect(imports.passwordWanted).toBe(2);
			expect(imports.arriving).toBe(1);
			mocks.get.mockRejectedValue(new ApiError(status, 'refused'));

			await imports.refresh(false);

			expect(imports.problem).toBe("You aren't signed in as an admin.");
			expect(imports.live).toBe(false);
			expect([imports.page, imports.queue]).toEqual([null, null]);
			expect([imports.passwordWanted, imports.arriving, imports.working]).toEqual([0, 0, 0]);

			await imports.refresh(false);
			expect(mocks.get).toHaveBeenCalledTimes(2);
		}
	);

	it('is asked for again once somebody else has signed in', async () => {
		mocks.get.mockRejectedValueOnce(new ApiError(403, 'refused')).mockResolvedValue(quiet);
		const imports = new Imports();
		await imports.refresh(false);

		imports.forgetRefusal();
		await imports.refresh(false);

		expect(imports.problem).toBeNull();
		expect(imports.live).toBe(true);
	});
});

it('reads once after the last of several reads, not once after each', async () => {
	mocks.get.mockResolvedValue(quiet);
	const imports = new Imports();
	await imports.refresh();
	await vi.advanceTimersByTimeAsync(SETTLE_MS / 2);
	await imports.refresh();
	expect(mocks.get).toHaveBeenCalledTimes(2);

	await vi.advanceTimersByTimeAsync(SETTLE_MS * 0.75);
	expect(mocks.get).toHaveBeenCalledTimes(2);

	await vi.advanceTimersByTimeAsync(SETTLE_MS * 3);
	expect(mocks.get).toHaveBeenCalledTimes(3);
	imports.stop();
});
