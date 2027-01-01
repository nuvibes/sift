import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type Snippet } from 'svelte';

import Panel from './FaceGroupsPanel.svelte';
import panelSource from './FaceGroupsPanel.svelte?raw';
import groupsSource from '../faces/FaceGroups.svelte?raw';
import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { noServerAt } from '../../../test-setup';

noServerAt(
	'/api/people',
	'/api/faces/references/strength',
	'/api/faces/fingerprints/offers',
	'/api/faces/work-left'
);

const mocks = vi.hoisted(() => ({
	toCheck: vi.fn(),
	replaced: [] as string[],
	at: {
		params: { queue: 'faces-to-name' },
		url: new URL('http://sift.test/organize/faces-to-name')
	} as { params: { queue: string }; url: URL }
}));

vi.mock('$app/state', () => ({
	page: {
		get params() {
			return mocks.at.params;
		},
		get url() {
			return mocks.at.url;
		},
		state: {}
	},
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));

vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	pushState: vi.fn(),
	replaceState: (url: string) => void mocks.replaced.push(url)
}));

vi.mock('$lib/people/faces.svelte', async (importOriginal) => ({
	...(await importOriginal<Record<string, unknown>>()),
	toCheck: mocks.toCheck
}));

vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	reloadOnLibraryChange: () => {}
}));

let host: HTMLElement;
let panel: Record<string, unknown> | undefined;
const reported: (Snippet | null)[] = [];
const pagers: (PagerProps | null)[] = [];

async function render(queue: string, search = '') {
	mocks.at.params = { queue };
	mocks.at.url = new URL(`http://sift.test/organize/${queue}${search}`);
	host = document.createElement('div');
	document.body.append(host);
	panel = mount(Panel, {
		target: host,
		props: {
			ontools: (tools: Snippet | null) => void reported.push(tools),
			onpaging: (pager: PagerProps | null) => void pagers.push(pager)
		}
	});
	flushSync();
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
}

beforeEach(() => {
	reported.length = 0;
	pagers.length = 0;
	mocks.replaced.length = 0;
	mocks.toCheck.mockReset();
	mocks.toCheck.mockResolvedValue({
		items: [],
		total: 0,
		offset: 0,
		small_groups: 4171,
		discarded_groups: 0
	});
});

afterEach(() => {
	if (panel) void unmount(panel);
	panel = undefined;
	host?.remove();
});

it('reports the chip to the tab line while there are small groups to open', async () => {
	await render('faces-to-name');

	expect(reported.at(-1)).toBeTypeOf('function');
	expect(host.querySelector('.rest')).toBeNull();
	expect(host.querySelector('.narrowing')).toBeNull();
	expect(host.textContent).not.toContain('small groups');
});

it('reports the chips on the small groups, where the lit one leads back', async () => {
	await render('faces-to-name', '?show=small');

	expect(reported.at(-1)).toBeTypeOf('function');
});

it('reports nothing where there is nowhere for it to lead', async () => {
	mocks.toCheck.mockResolvedValue({
		items: [],
		total: 0,
		offset: 0,
		small_groups: 0,
		discarded_groups: 0
	});

	await render('faces-to-name');

	expect(reported.filter((one) => one !== null)).toEqual([]);
});

it('asks for the discarded groups where the address says so, and says what they are', async () => {
	mocks.toCheck.mockResolvedValue({
		items: [{ kind: 'group', id: 'g1', size: 9, status: 'ignored', faces: [] }],
		total: 1,
		offset: 0,
		small_groups: 0,
		discarded_groups: 1
	});
	await render('faces-to-name', '?show=discarded');

	expect(mocks.toCheck.mock.calls.map((call) => call[1])).toEqual(['ignored']);
	expect(pagers.at(-1)).toMatchObject({ noun: 'discarded groups' });
	expect(host.textContent).toContain(
		"Sift doesn't ask about groups you discarded. You can restore them at any time."
	);
});

it('says nothing of discarding over the groups waiting for a name', async () => {
	mocks.toCheck.mockImplementation(async (query) => listing(query));
	await render('faces-to-name');
	expect(host.textContent).not.toContain('discarded');
});

it('takes the chips back as it goes', async () => {
	await render('faces-to-name');
	expect(reported.at(-1)).toBeTypeOf('function');
	void unmount(panel as Record<string, unknown>);
	panel = undefined;
	flushSync();

	expect(reported.at(-1)).toBeNull();
});

const LISTED = 135;

function listing(query: { limit: number; offset?: number; from?: string }) {
	const offset = query.from ? Number(query.from.replace('g', '')) : (query.offset ?? 0);
	const length = Math.max(0, Math.min(query.limit, LISTED - offset));
	return {
		items: Array.from({ length }, (_x, i) => ({
			kind: 'group',
			id: `g${offset + i}`,
			size: 9,
			status: 'open',
			faces: []
		})),
		total: LISTED,
		offset,
		small_groups: 4171
	};
}

it('comes back to the page it was left on, asking once, with the pager saying where', async () => {
	mocks.toCheck.mockImplementation(async (query) => listing(query));

	await render('faces-to-name', '?from=g48');

	expect(mocks.toCheck.mock.calls.map((call) => call[0])).toEqual([{ limit: 24, from: 'g48' }]);
	expect(mocks.toCheck.mock.calls[0][2]).toBe('group');
	expect(pagers.at(-1)).toMatchObject({ offset: 48, shown: 24, total: LISTED });
	expect(host.textContent).not.toContain('g0');
});

it('writes the first group on screen to the address, so Back and the crumb can find it', async () => {
	mocks.toCheck.mockImplementation(async (query) => listing(query));

	await render('faces-to-name');
	(pagers.at(-1) as PagerProps).onnext();
	for (let turn = 0; turn < 6; turn += 1) await Promise.resolve();
	flushSync();

	expect(mocks.toCheck.mock.calls.map((call) => call[0])).toEqual([
		{ limit: 24, offset: 0 },
		{ limit: 24, offset: 24 }
	]);
	expect(mocks.replaced.at(-1)).toBe('/organize/faces-to-name?from=g24&near=24');
});

it('keeps the small groups in the anchor it writes, so the way back reopens them', async () => {
	mocks.toCheck.mockImplementation(async (query) => listing(query));

	await render('faces-to-name', '?show=small&from=g24');

	expect(mocks.toCheck.mock.calls.map((call) => [call[0], call[1]])).toEqual([
		[{ limit: 24, from: 'g24' }, 'small']
	]);
	expect(pagers.at(-1)).toMatchObject({ offset: 24, noun: 'small groups' });
});

it('pages groups by a noun the empty pager can say: "No unnamed groups"', async () => {
	await render('faces-to-name');
	await vi.waitFor(() => expect(pagers.at(-1)).toMatchObject({ noun: 'unnamed groups' }));
});

it('measures the wall it hands its rows to, so a page is whole rows of it', () => {
	expect(panelSource).toContain("new CardPaging(PAGE, 'faces.unnamed')");
	expect(panelSource).toContain('measure={paging.cards}');
	expect(groupsSource).toContain('<CardWall cards={handed ? measure : paging.cards}>');
});

it('says groups appear as the scan goes on while a scan still has files to look at', async () => {
	mocks.toCheck.mockResolvedValue({ items: [], total: 0, offset: 0, small_groups: 0 });
	const answered = vi.fn(async (input: RequestInfo | URL) => {
		const url = new URL(String(input instanceof Request ? input.url : input), 'http://sift.test');
		if (url.pathname !== '/api/faces/work-left') throw new TypeError('not listening');
		return new Response(JSON.stringify({ files: 1234, moments: 2000 }), {
			headers: { 'content-type': 'application/json' }
		});
	});
	vi.stubGlobal('fetch', answered);
	try {
		await render('faces-to-name');
		for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
		flushSync();
	} finally {
		vi.unstubAllGlobals();
	}

	expect(host.textContent).toContain('Sift is still scanning 1,234 files for faces.');
	expect(host.textContent).toContain('Groups appear here during the scan.');
	expect(host.textContent).not.toContain('Faces Sift doesn');
});

it('says what the tab is for once no scan has files left', async () => {
	mocks.toCheck.mockResolvedValue({ items: [], total: 0, offset: 0, small_groups: 0 });

	await render('faces-to-name');

	expect(host.textContent).toContain('Faces Sift doesn');
	expect(host.textContent).not.toContain('Groups appear here during the scan');
});
