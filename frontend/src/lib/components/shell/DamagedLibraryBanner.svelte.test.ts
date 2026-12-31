import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import DamagedLibraryBanner from './DamagedLibraryBanner.svelte';

/*
 * The banner that says the library is damaged and nothing is being written. Not on the design
 * gallery: the server state it reports cannot be produced on demand, so its two states are looked
 * at here.
 */

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | null = null;

function answering(body: unknown): void {
	vi.stubGlobal(
		'fetch',
		vi.fn(async () => ({ ok: true, json: async () => body }) as unknown as Response)
	);
}

async function draw(): Promise<HTMLElement> {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(DamagedLibraryBanner, { target: host });
	flushSync();
	// The look is a fetch and a JSON read, then the state lands.
	for (let turn = 0; turn < 5; turn += 1) await tick();
	flushSync();
	return host;
}

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	vi.unstubAllGlobals();
});

describe('a library whose database is damaged', () => {
	it('says nothing while the server writes as usual', async () => {
		answering({ status: 'ok' });
		const shown = await draw();
		expect(shown.querySelector('[data-testid="damaged-library-banner"]')).toBeNull();
	});

	it('says plainly that nothing is being saved, and who can repair it', async () => {
		answering({ status: 'ok', writing: 'stopped' });
		const shown = await draw();
		const banner = shown.querySelector('[data-testid="damaged-library-banner"]');
		const said = (banner?.textContent ?? '').replace(/\s+/g, ' ');
		expect(said).toContain(
			"This library's database is damaged, so Sift stopped saving changes to prevent more damage"
		);
		expect(said).toContain('An admin can repair the library on this page.');
		// Signed out, or a guest: nothing to press.
		expect(banner?.querySelector('button')).toBeNull();
	});

	it('follows a repair as it runs, with the step and the time left', async () => {
		answering({
			status: 'ok',
			writing: 'stopped',
			state: 'running',
			step: 'rebuilding',
			seconds_left: 1500
		});
		const shown = await draw();
		const said = (shown.textContent ?? '').replace(/\s+/g, ' ');
		expect(said).toContain(
			"Repairing the library: rebuilding the library, about 25 minutes left. Sift can't save anything until it's done."
		);
	});

	it('says no time left while the repair has none to give', async () => {
		answering({ status: 'ok', writing: 'stopped', state: 'running', step: 'copying' });
		const shown = await draw();
		const said = (shown.textContent ?? '').replace(/\s+/g, ' ');
		expect(said).toContain(
			"Repairing the library: copying the library. Sift can't save anything until it's done."
		);
	});

	it('says a repair that failed changed nothing, and where a backup is restored', async () => {
		answering({ status: 'ok', writing: 'stopped', state: 'failed' });
		const shown = await draw();
		const said = (shown.textContent ?? '').replace(/\s+/g, ' ');
		expect(said).toContain('nothing was changed');
		expect(said).toContain('Backup and restore');
	});
});
