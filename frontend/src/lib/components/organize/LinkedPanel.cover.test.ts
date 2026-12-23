/* The kind of link shown, chosen from the bar and kept in the address, each kind its own list. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { pressWithMouse } from '../../../test-setup';
import LinkedPanel from './LinkedPanel.svelte';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	goto: vi.fn(),
	at: { url: new URL('http://sift.test/organize/linked') }
}));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));
vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	mocks.at = reactiveProps({ url: new URL('http://sift.test/organize/linked') });
	return { page: mocks.at, navigating: { to: null } };
});
vi.mock('$app/navigation', () => ({
	goto: mocks.goto,
	pushState: vi.fn(),
	replaceState: vi.fn()
}));

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

let pager: PagerProps | null = null;

beforeEach(async () => {
	mocks.at.url = new URL('http://sift.test/organize/linked');
	mocks.goto.mockImplementation((to: string) => {
		mocks.at.url = new URL(to, mocks.at.url);
	});
	mocks.get.mockImplementation(
		async (_path: string, { query }: { query: { limit: string; offset?: string } }) => {
			const offset = Number(query.offset ?? 0);
			return {
				items: Array.from({ length: Number(query.limit) }, (_, at) => ({
					subject: 'person',
					id: `p${offset + at}`,
					name: `reed ${offset + at}`,
					box_id: 'b1',
					box: 'the box',
					known_as: null,
					fetched_at: 0,
					said: []
				})),
				total: 500,
				offset,
				files: 0
			};
		}
	);
	drawn = mount(LinkedPanel, {
		target: document.body,
		props: { onpaging: (now) => void (pager = now) }
	}) as Record<string, unknown>;
	await settle();
});

const asked = () => mocks.get.mock.calls.at(-1)![1].query;

async function choose(label: string) {
	pressWithMouse(document.querySelector('[aria-label="Which kind"]')!);
	flushSync();
	const item = [...document.querySelectorAll('.ui-select-item')].find((one) =>
		one.textContent?.includes(label)
	);
	pressWithMouse(item!);
	await settle();
}

it('reads the kind chosen from its top, whatever page of the last was open', async () => {
	pager!.onnext();
	await settle();
	expect(Number(asked().offset)).toBeGreaterThan(0);
	const reads = mocks.get.mock.calls.length;

	await choose('Sites');

	expect(mocks.goto).toHaveBeenLastCalledWith('/organize/linked?kind=site', { reset: false });
	expect(asked()).toMatchObject({ subject: 'site', offset: '0' });
	expect(mocks.get).toHaveBeenCalledTimes(reads + 1);
	expect(pager!.offset).toBe(0);
});

it('goes back to every kind at the plain address', async () => {
	await choose('Tags');
	expect(asked()).toMatchObject({ subject: 'tag', offset: '0' });

	await choose('Everything');

	expect(mocks.goto).toHaveBeenLastCalledWith('/organize/linked', { reset: false });
	expect(asked()).toMatchObject({ subject: '' });
});
