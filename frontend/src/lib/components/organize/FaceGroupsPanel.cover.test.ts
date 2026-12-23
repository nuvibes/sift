/* The way into the small groups and back out, as the tab line draws it. */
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

/** The link the panel hands the tab line, drawn there. */
async function link(search: string, small_groups: number) {
	mocks.at.url = new URL(`http://sift.test/organize/faces-to-name${search}`);
	mocks.toCheck.mockResolvedValue({ items: [], total: 0, offset: 0, small_groups });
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
	const found = line.querySelector('a')!;
	return [words(found), found.getAttribute('href')];
}

it.each([
	['', 1, '1 small group', '/organize/faces-to-name?show=small'],
	['', 4171, '4,171 small groups', '/organize/faces-to-name?show=small']
])(
	'counts the small groups and leads to them, given %o and %i',
	async (search, count, said, href) => {
		expect(await link(search, count)).toEqual([said, href]);
	}
);

it('leads back from the small groups', async () => {
	const [said, href] = await link('?show=small', 3);

	expect(said).toContain('Back to the groups');
	expect(href).toBe('/organize/faces-to-name');
});
