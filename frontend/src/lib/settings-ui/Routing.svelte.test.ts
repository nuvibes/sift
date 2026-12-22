// SPDX-License-Identifier: AGPL-3.0-or-later
/* Which tunnel each Site uses: what is offered, what a choice sends, and a tunnel deleted under a
 * Site that still names it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { api, ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { pressWithMouse } from '../../test-setup';
import Routing from './Routing.svelte';
import { COPY as PANE } from './Sites.search';

const COPY = PANE.routing;
const SWEDEN = { id: 't1', name: 'Sweden', enabled: true, up: true };

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
let tunnels: object[];
let routes: { default: string; sites: Record<string, string>; available: object[] };

beforeEach(() => {
	show.mockReset();
	tunnels = [SWEDEN];
	routes = {
		default: 'direct',
		sites: {},
		available: [
			{ key: 'b', name: 'Vimeo' },
			{ key: 'a', name: 'Bluesky' }
		]
	};
	vi.spyOn(api, 'get').mockImplementation((async (path: string) =>
		path === '/tunnels' ? tunnels : routes) as never);
	vi.spyOn(api, 'put').mockResolvedValue(undefined as never);
	vi.spyOn(api, 'del').mockResolvedValue(undefined as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function draw(): Promise<void> {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(Routing, { target: host });
	await settle();
}

/* The Sites' own rows, under the default's. */
const rows = () => [...host.querySelectorAll('.name')].map(words).slice(1);
const box = (label: string) => host.querySelector<HTMLElement>(`[aria-label="${label}"]`);

async function open(label: string): Promise<HTMLElement[]> {
	pressWithMouse(box(label));
	await settle();
	return [...document.querySelectorAll<HTMLElement>('[role="option"]')];
}

async function choose(label: string, option: string): Promise<void> {
	const found = (await open(label)).find((one) => words(one) === option);
	if (!found) throw new Error(`${option} is not offered`);
	found.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
	found.click();
	await settle();
}

describe('each Site', () => {
	it('is listed by name, following the default until one is chosen for it', async () => {
		await draw();
		expect(rows()).toEqual(['Bluesky', 'Vimeo']);
		expect((await open(COPY.connectionFor('Vimeo'))).map(words)).toEqual([
			COPY.useDefault,
			COPY.direct,
			'Sweden'
		]);
	});

	it('is sent to the tunnel chosen, and back to the default', async () => {
		await draw();
		await choose(COPY.connectionFor('Vimeo'), 'Sweden');
		expect(vi.mocked(api.put).mock.calls[0]).toEqual([
			'/download-routes/b',
			{ body: { route: 't1' } }
		]);
		void unmount(drawn!);
		document.body.innerHTML = '';
		routes.sites = { b: 't1' };
		await draw();
		await choose(COPY.connectionFor('Vimeo'), COPY.useDefault);
		expect(api.del).toHaveBeenCalledWith('/download-routes/b');
	});

	it('says which tunnel it is using, and when that one is not connected', async () => {
		routes.sites = { a: 't1', b: 't2' };
		tunnels = [SWEDEN, { ...SWEDEN, id: 't2', name: 'Norway', up: false }];
		await draw();
		const names = rows();
		expect(names[0]).toContain(COPY.using('Sweden'));
		expect(names[1]).toContain(COPY.down('Norway'));
	});

	it('says why a choice was refused', async () => {
		vi.mocked(api.put).mockRejectedValue(new ApiError(409, 'no', 'That tunnel was deleted'));
		await draw();
		await choose(COPY.connectionFor('Vimeo'), 'Sweden');
		expect(show).toHaveBeenCalledWith('That tunnel was deleted', { tone: 'error' });
	});
});

describe('a deleted tunnel', () => {
	it('is named on what still uses it, the default too, with every way out offered', async () => {
		tunnels = [];
		routes.default = 'gone';
		routes.sites = { a: 'gone' };
		await draw();
		expect(rows()[0]).toContain(COPY.itsDeleted);
		expect(words(box(COPY.defaultLabel))).toContain(COPY.deleted);
		expect((await open(COPY.connectionFor('Bluesky'))).map(words)).toEqual([
			COPY.deleted,
			COPY.useDefault,
			COPY.direct
		]);
	});
});

describe('with no tunnel at all', () => {
	it('lists no Site, and says there is nothing to choose yet', async () => {
		tunnels = [];
		await draw();
		expect(rows()).toEqual([]);
		expect(words(host)).toContain(COPY.nothingYet);
	});
});
