// SPDX-License-Identifier: AGPL-3.0-or-later
/* One chain's address left for another's: each answer is drawn only under its own. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ at: null as unknown as { params: { id: string } } }));

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const at = reactiveProps<{ params: { id: string } }>({ params: { id: 'phash:a1' } });
	mocks.at = at;
	return {
		navigating: { to: null },
		page: {
			state: {},
			url: new URL('http://localhost/organize/duplicates'),
			get params() {
				return at.params;
			}
		}
	};
});

await import('$app/state');
const { api, ApiError } = await import('$lib/api/client');
const { words } = await import('$lib/design/testing.svelte');
const ChainDetail = (await import('./ChainDetail.svelte')).default;

const file = (id: string) => ({
	id,
	original_filename: `${id}.mp4`,
	concealed: false,
	where: '',
	media_type: 'video',
	size_bytes: 2_000_000,
	width: 1920,
	height: 1080,
	duration_ms: 65_000,
	added_at: null,
	art: null,
	container: 'mp4'
});
const chain = (...ids: string[]) => ({
	method: 'phash',
	distance: 3,
	keeper: null,
	too_big: true,
	files: ids.map(file)
});

let out: Record<string, { land: (answer: unknown) => void; refuse: (why: Error) => void }>;
let drawn: ReturnType<typeof mount> | undefined;

beforeEach(() => {
	out = {};
	mocks.at.params = { id: 'phash:a1' };
	vi.spyOn(api, 'get').mockImplementation(
		((path: string) =>
			new Promise((land: (answer: unknown) => void, refuse: (why: Error) => void) => {
				out[path] = { land, refuse };
			})) as never
	);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function open(): Promise<void> {
	drawn = mount(ChainDetail, { target: document.body });
	await settle();
}

async function go(id: string): Promise<void> {
	mocks.at.params = { id };
	await settle();
}

const FIRST = '/dedup/groups/phash/a1';
const SECOND = '/dedup/groups/phash/b1';
const said = () => words(document.body);

it('draws the open chain, whichever is read last', async () => {
	await open();
	await go('phash:b1');
	out[SECOND].land(chain('noon', 'dusk'));
	await settle();
	out[FIRST].land(chain('dawn', 'rain', 'snow'));
	await settle();
	expect(said()).toContain('noon.mp4');
	expect(said()).not.toContain('dawn.mp4');
});

it('does not say the open chain has gone because the last one has', async () => {
	await open();
	await go('phash:b1');
	out[SECOND].land(chain('noon', 'dusk'));
	await settle();
	out[FIRST].refuse(new ApiError(404, 'Not Found'));
	await settle();
	expect(said()).toContain('noon.mp4');
	expect(said()).not.toContain('no longer here');
});

it('offers no file of the last chain while the next is read', async () => {
	await open();
	out[FIRST].land(chain('dawn', 'rain'));
	await settle();
	expect(said()).toContain('dawn.mp4');
	await go('phash:b1');
	expect(said()).not.toContain('dawn.mp4');
});
