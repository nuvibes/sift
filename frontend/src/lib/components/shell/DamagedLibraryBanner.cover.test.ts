/* An admin repairing a damaged library from the banner that says it is one. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const server = vi.hoisted(() => ({ stopped: vi.fn(), state: vi.fn(), ask: vi.fn() }));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/shell/health', () => ({ writingStopped: server.stopped }));
vi.mock('$lib/shell/repair', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/shell/repair')>()),
	repairState: server.state,
	askRepair: server.ask
}));

import { ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { IDLE, type Repair } from '$lib/shell/repair';
import DamagedLibraryBanner from './DamagedLibraryBanner.svelte';

const at = (more: Partial<Repair>): Repair => ({ ...IDLE, ...more });

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.useFakeTimers();
	server.stopped.mockReset().mockResolvedValue(true);
	server.state.mockReset().mockResolvedValue(at({}));
	server.ask.mockReset().mockResolvedValue(at({ state: 'running', step: 'copying' }));
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.useRealTimers();
	document.body.innerHTML = '';
});

async function pass(ms: number): Promise<void> {
	await vi.advanceTimersByTimeAsync(ms);
	flushSync();
}

async function draw(): Promise<void> {
	drawn = mount(DamagedLibraryBanner, { target: document.body }) as Record<string, unknown>;
	flushSync();
	await pass(0);
}

const said = () => words(document.querySelector('[data-testid="damaged-library-banner"]'));
const repair = () =>
	document.querySelector<HTMLButtonElement>('[data-testid="damaged-library-banner"] button');

describe('an admin with a damaged library', () => {
	it('is offered the repair rather than sent to somebody else', async () => {
		await draw();
		expect(said()).toContain(
			"This library's database is damaged, so Sift stopped saving changes to prevent more damage"
		);
		expect(said()).not.toContain('An admin can repair');
		expect(words(repair())).toBe('Repair');
	});

	it('presses once, and reads the repair instead of the damage as soon as it is taken', async () => {
		let taken: (answer: Repair) => void = () => {};
		server.ask.mockReturnValue(new Promise((resolve) => (taken = resolve)));
		await draw();
		repair()!.click();
		flushSync();
		expect(repair()!.disabled).toBe(true);
		repair()!.click();
		expect(server.ask).toHaveBeenCalledOnce();

		taken(at({ state: 'running', step: 'proving', seconds_left: 1500 }));
		await pass(0);
		expect(said()).toBe(
			"Repairing the library: checking the rebuilt copy, about 25 minutes left. Sift can't save anything until it's done."
		);
		expect(repair()).toBeNull();
	});

	it("is told why in the server's words when it will not start, and may press again", async () => {
		server.ask.mockRejectedValueOnce(
			new ApiError(409, 'refused', 'There is no room on the disk for a second copy.')
		);
		await draw();
		repair()!.click();
		await pass(0);
		expect(said()).toContain('There is no room on the disk for a second copy.');
		expect(repair()!.disabled).toBe(false);

		repair()!.click();
		await pass(0);
		expect(said()).toContain('Repairing the library: copying the library.');
	});
});

describe('following a repair', () => {
	it('reads it every second to its end, and then once a minute', async () => {
		server.state.mockResolvedValue(at({ state: 'running', step: 'rebuilding' }));
		await draw();
		expect(said()).toContain('rebuilding the library');

		server.state.mockResolvedValue(at({ state: 'running', step: 'swapping' }));
		await pass(1000);
		expect(said()).toContain('switching to the rebuilt copy');

		server.state.mockResolvedValue(at({ state: 'done' }));
		await pass(1000);
		expect(said()).toBe(
			'Sift repaired the library and is restarting. This page reloads automatically. If you signed in after the damage was found, sign in again.'
		);
		server.state.mockClear();
		await pass(59_000);
		expect(server.state).not.toHaveBeenCalled();
		await pass(1000);
		expect(server.state).toHaveBeenCalledOnce();
	});

	it('goes away once the library is well, and stops asking once it is gone itself', async () => {
		await draw();
		server.stopped.mockResolvedValue(false);
		await pass(60_000);
		expect(document.querySelector('[data-testid="damaged-library-banner"]')).toBeNull();

		unmount(drawn!, { outro: false });
		drawn = null;
		server.stopped.mockClear();
		await pass(180_000);
		expect(server.stopped).not.toHaveBeenCalled();
	});
});
