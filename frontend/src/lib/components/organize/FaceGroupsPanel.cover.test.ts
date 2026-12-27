/* The two chips of Unnamed faces, the small groups and the discarded ones, as the tab line draws
 * them. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type Snippet } from 'svelte';
import { Panel } from '$lib/components/common';
import { words } from '$lib/design/testing.svelte';
import FaceGroupsPanel from './FaceGroupsPanel.svelte';

const mocks = vi.hoisted(() => ({
	toCheck: vi.fn(),
	at: { params: { queue: 'faces-to-name' }, url: new URL('http://sift.test/organize') }
}));

vi.mock('$app/state', () => ({ page: mocks.at, navigating: { to: null } }));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: vi.fn()
}));
vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/people/faces.svelte')>()),
	toCheck: mocks.toCheck
}));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: async () => ({ files: 0 }) }
}));
/* The wall of groups has tests of its own, and is not what the tab line draws. */
vi.mock('../faces/FaceGroups.svelte', () => ({ default: () => ({}) }));

let drawn: Record<string, unknown>[] = [];

afterEach(() => {
	for (const one of drawn) void unmount(one);
	drawn = [];
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

/** The chips the panel hands the tab line, drawn there: words, address, and whether chosen. */
async function chips(search: string, small_groups: number, discarded_groups: number) {
	mocks.at.url = new URL(`http://sift.test/organize/faces-to-name${search}`);
	mocks.toCheck.mockResolvedValue({
		items: [],
		total: 0,
		offset: 0,
		small_groups,
		discarded_groups
	});
	let tools: Snippet | null = null;
	drawn.push(
		mount(FaceGroupsPanel, {
			target: document.body,
			props: { ontools: (now) => void (tools = now) }
		}) as Record<string, unknown>
	);
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
	const line = document.body.appendChild(document.createElement('div'));
	drawn.push(
		mount(Panel, { target: line, props: { children: tools! } }) as Record<string, unknown>
	);
	flushSync();
	return [...line.querySelectorAll('a')].map((one) => [
		words(one),
		one.getAttribute('href'),
		one.getAttribute('aria-current')
	]);
}

const WALL = '/organize/faces-to-name';
const SMALL = `${WALL}?show=small`;
const DISCARDED = `${WALL}?show=discarded`;

it.each([
	[1, 1, '1 small group', '1 discarded group'],
	[4171, 1200, '4,171 small groups', '1,200 discarded groups']
])('counts both and leads to each, given %i and %i', async (small, discarded, first, second) => {
	expect(await chips('', small, discarded)).toEqual([
		[first, SMALL, null],
		[second, DISCARDED, null]
	]);
});

it.each([
	[3, 0, [['3 small groups', SMALL, null]]],
	[0, 2, [['2 discarded groups', DISCARDED, null]]]
])('draws no chip that leads to nothing, given %i and %i', async (small, discarded, drawn) => {
	expect(await chips('', small, discarded)).toEqual(drawn);
});

it('lights the list on screen, which pressed again leads back to every group', async () => {
	expect(await chips('?show=small', 3, 2)).toEqual([
		['3 small groups', WALL, 'page'],
		['2 discarded groups', DISCARDED, null]
	]);
	document.body.innerHTML = '';
	expect(await chips('?show=discarded', 3, 2)).toEqual([
		['3 small groups', SMALL, null],
		['2 discarded groups', WALL, 'page']
	]);
});

it('keeps the lit chip when its list has emptied, so there is a way back', async () => {
	expect(await chips('?show=discarded', 0, 0)).toEqual([['0 discarded groups', WALL, 'page']]);
});
