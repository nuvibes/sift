/* The tab searched by a person's name: the box writes the address, and new words are read from the
 * top of their own list. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type Snippet } from 'svelte';
import { Panel } from '$lib/components/common';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import SuggestionsPanel from './SuggestionsPanel.svelte';

const mocks = vi.hoisted(() => ({
	toCheck: vi.fn(),
	at: { url: new URL('http://sift.test/organize/faces') }
}));

vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	mocks.at = reactiveProps({ url: new URL('http://sift.test/organize/faces') });
	return { page: mocks.at, navigating: { to: null } };
});
vi.mock('$app/navigation', () => ({
	goto: (to: string) => void (mocks.at.url = new URL(to, mocks.at.url)),
	pushState: vi.fn(),
	replaceState: vi.fn()
}));
vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/people/faces.svelte')>()),
	toCheck: mocks.toCheck
}));

let drawn: Record<string, unknown>[] = [];
let pager: PagerProps | null = null;
let tools: Snippet | null = null;

beforeEach(() => {
	mocks.at.url = new URL('http://sift.test/organize/faces');
	mocks.toCheck.mockImplementation(async (query: { limit: number; offset?: number }) => {
		const offset = query.offset ?? 0;
		return {
			items: Array.from({ length: query.limit }, (_, at) => ({
				kind: 'person',
				id: `p${offset + at}`,
				size: 1,
				person_name: 'Bryn Calloway',
				faces: []
			})),
			total: 500,
			offset
		};
	});
});

afterEach(() => {
	for (const one of drawn) void unmount(one);
	drawn = [];
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await tick();
	flushSync();
}

async function draw() {
	drawn.push(
		mount(SuggestionsPanel, {
			target: document.body,
			props: { onpaging: (now) => void (pager = now), ontools: (now) => void (tools = now) }
		}) as Record<string, unknown>
	);
	await settle();
}

const asked = () => mocks.toCheck.mock.calls.at(-1)!;

it('reads the names typed in its box from the top, whatever page was open', async () => {
	await draw();
	pager!.onnext();
	await settle();
	expect(pager!.offset).toBeGreaterThan(0);
	const header = document.body.appendChild(document.createElement('div'));
	drawn.push(
		mount(Panel, { target: header, props: { label: 'tools', children: tools! } }) as Record<
			string,
			unknown
		>
	);
	flushSync();
	const reads = mocks.toCheck.mock.calls.length;

	const box = header.querySelector('input')!;
	box.value = 'bryn';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	await vi.waitFor(() => expect(mocks.at.url.searchParams.get('who')).toBe('bryn'));
	await settle();

	expect(asked()[3]).toBe('bryn');
	expect(asked()[0]).toMatchObject({ offset: 0 });
	expect(mocks.toCheck).toHaveBeenCalledTimes(reads + 1);
	expect(pager!.offset).toBe(0);
});

it('says there is nothing to confirm where nobody was searched for', async () => {
	mocks.toCheck.mockResolvedValue({ items: [], total: 0, offset: 0 });
	await draw();

	expect(document.body.textContent).toContain('Nothing to confirm');
	expect(document.body.textContent).not.toContain('No people match');
});
