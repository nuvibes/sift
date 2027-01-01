import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { words } from '$lib/design/testing.svelte';
import { settingChanges } from '$lib/library/changes.svelte';
import { noServerAt } from '../../../test-setup';
import { flushSync, mount, unmount } from 'svelte';

import Queue from './+page.svelte';
import { session } from '$lib/shell/session.svelte';

noServerAt('/api/settings');

const mocks = vi.hoisted(() => ({
	board: vi.fn(),
	held: { found: null } as { found: unknown },
	at: { params: { queue: 'folders' } } as { params: { queue: string } },
	panel: null as unknown,
	only: [] as string[][],
	onLibrary: null as (() => void) | null
}));

vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const at = reactiveProps<{ params: { queue: string } }>({ params: { queue: 'folders' } });
	mocks.at = at;
	return {
		page: {
			get params() {
				return at.params;
			},
			get url() {
				return new URL(`http://sift.test/organize/${at.params.queue}`);
			}
		}
	};
});

vi.mock('$lib/organize/organize.svelte', async (importOriginal) => {
	const real = await importOriginal<Record<string, unknown>>();
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const held = reactiveProps<{ found: unknown }>({ found: null });
	mocks.held = held;
	return {
		...real,
		heldBoard: {
			asking: null as Promise<unknown> | null,
			get found() {
				return held.found;
			},
			async refresh() {
				const asking = Promise.resolve(mocks.board()).then((answer) => {
					held.found = answer;
					return answer;
				});
				this.asking = asking;
				try {
					return await asking;
				} finally {
					if (this.asking === asking) this.asking = null;
				}
			},
			async ensure() {
				if (held.found !== null) return;
				await (this.asking ?? this.refresh());
			},
			async refreshOnly(names: string[]) {
				mocks.only.push(names);
				const answer = await Promise.resolve(mocks.board());
				held.found = answer;
				return answer;
			}
		}
	};
});

vi.mock('$lib/library/changes.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/library/changes.svelte')>(
		'$lib/library/changes.svelte'
	)),
	reloadOnLibraryChange: (reload: () => void) => {
		mocks.onLibrary = reload;
	}
}));

vi.mock('$lib/organize/panels', async (importOriginal) => {
	const real = await importOriginal<Record<string, unknown>>();
	const Separator = (await import('$lib/components/common/Separator.svelte')).default;
	return { ...real, panelFor: () => mocks.panel ?? Separator };
});

let host: HTMLElement;
let screen: Record<string, unknown> | undefined;

function queue(over: Record<string, unknown> = {}) {
	return {
		name: 'folders',
		title: 'Folders',
		decision: 'Say who a folder is.',
		verb: 'folders to answer',
		verb_one: 'folder to answer',
		icon: 'folder',
		count: 1,
		band: 'decision',
		group: null,
		group_title: null,
		pending: true,
		preview: [],
		...over
	};
}

async function render() {
	host = document.createElement('div');
	document.body.append(host);
	screen = mount(Queue, { target: host });
	flushSync();
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
}

beforeEach(() => {
	mocks.panel = null;
	mocks.at.params = { queue: 'folders' };
	mocks.held.found = null;
	mocks.board.mockReset();
	mocks.only = [];
	mocks.onLibrary = null;
	mocks.board.mockResolvedValue({ queues: [queue()], decisions: [], decided: 0 });
});

afterEach(() => {
	if (screen) void unmount(screen);
	screen = undefined;
	host?.remove();
	vi.clearAllMocks();
});

it('asks the board and draws the panel the registry says belongs to this queue', async () => {
	await render();

	expect(mocks.board).toHaveBeenCalled();
	expect(host.querySelector('.separator')).not.toBeNull();
});

it('says to a guest what Organize says, and draws no panel to ask and fail', async () => {
	session.viewer = { id: 'g', username: 'sam', role: 'guest' } as never;

	await render();

	expect(host.textContent).toContain('Only an admin of this library can use Organize.');
	expect(host.textContent).not.toContain("couldn't be loaded");
	expect(host.querySelector('.separator')).toBeNull();
	session.viewer = undefined;
});

it('says plainly that there is no queue of that name, rather than drawing an error page', async () => {
	mocks.at.params = { queue: 'nowhere' };

	await render();

	expect(host.textContent).toContain("Sift couldn't find that page in Organize");
	expect(host.textContent).toContain('Check the address for typos.');
	expect(host.querySelector('.separator')).toBeNull();
});

it('draws a queue once the feature behind it is turned on, without a reload', async () => {
	mocks.board.mockResolvedValue({ queues: [], decisions: [], decided: 0 });
	await render();
	expect(host.textContent).toContain("Sift couldn't find that page in Organize");

	mocks.board.mockResolvedValue({ queues: [queue()], decisions: [], decided: 0 });
	settingChanges.changed();
	flushSync();
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();

	expect(host.textContent).not.toContain("Sift couldn't find that page in Organize");
	expect(host.querySelector('.separator')).not.toBeNull();
	expect(mocks.only).toEqual([]);
});

it("draws the queue's own sentence under its title, and the advice after it", async () => {
	mocks.board.mockResolvedValue({
		queues: [queue({ advice: 'Work from the top.' })],
		decisions: [],
		decided: 0
	});

	await render();

	expect(host.textContent).toContain('Say who a folder is. Work from the top.');
});

it('draws work waiting elsewhere as a line of its own under the lede, with its link', async () => {
	mocks.board.mockResolvedValue({
		queues: [
			queue({
				advice: 'Work from the top.',
				aside: { said: '6 IDs are waiting for a username.', link: 'Open Sites', href: '/sites' }
			})
		],
		decisions: [],
		decided: 0
	});

	await render();

	const aside = host.querySelector('.lede .aside');
	expect(aside?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
		'6 IDs are waiting for a username. Open Sites'
	);
	expect(aside?.querySelector('a')?.getAttribute('href')).toBe('/sites');
	expect(host.querySelector('.lede')?.textContent).toContain(
		'Say who a folder is. Work from the top.'
	);
});

it("titles the page with its group's name, and puts the tabs and the sentence under it", async () => {
	mocks.at.params = { queue: 'faces' };
	mocks.board.mockResolvedValue({
		queues: [
			queue({
				name: 'faces',
				title: 'Faces to confirm',
				group: 'faces',
				group_title: 'Faces',
				icon: 'person'
			}),
			queue({ name: 'faces-to-name', title: 'Unnamed faces', group: 'faces' })
		],
		decisions: [],
		decided: 0
	});

	await render();

	const heading = host.querySelector('.page-header h1');
	expect(words(heading)).toBe('Faces');
	expect(heading?.classList.contains('clipped')).toBe(false);
	const line = host.querySelector('.tab-line');
	expect(line?.previousElementSibling?.classList.contains('page-header')).toBe(true);
	expect(line?.nextElementSibling?.textContent).toContain('Say who a folder is.');
});

it('titles a queue standing alone with its own name', async () => {
	await render();

	expect(words(host.querySelector('.page-header h1'))).toBe('Folders');
	expect(host.querySelector('.tab-line')).toBeNull();
});

it('draws nothing of the work above the heading', async () => {
	await render();

	expect(host.textContent).not.toContain('What happened here');
	expect(host.textContent).not.toContain('All activity');
});

it("draws a panel's reported controls at the far end of the tab line", async () => {
	mocks.panel = (await import('./ToolsProbe.test.svelte')).default;

	await render();

	const controls = host.querySelector('.page-header .controls');
	expect(controls?.querySelector('.probe-tool')?.textContent?.trim()).toBe('Probe tool');
	expect(host.querySelector('.probe-body')?.closest('.page-header')).toBeNull();
});

it('draws no pager under a page with nothing on it, and one under a page with rows', async () => {
	mocks.panel = (await import('./PagerProbe.test.svelte')).default;

	document.body.dataset.probeTotal = '0';
	await render();
	expect(host.querySelector('.frame-footer')).toBeNull();
	void unmount(screen!);
	screen = undefined;
	host.remove();

	document.body.dataset.probeTotal = '40';
	await render();
	expect(host.querySelector('.frame-footer')).not.toBeNull();
	delete document.body.dataset.probeTotal;
});

it('keeps the pager in its place while the list it counts is coming', async () => {
	mocks.panel = (await import('./PagerProbe.test.svelte')).default;

	document.body.dataset.probeTotal = '0';
	document.body.dataset.probeLoading = '';
	await render();
	delete document.body.dataset.probeTotal;
	delete document.body.dataset.probeLoading;
	const foot = host.querySelector('.frame-footer');
	expect(foot?.querySelector('[aria-label="Next page"]')).not.toBeNull();
	expect(foot?.textContent).not.toContain('matches');
});

it('draws nothing there for a panel that never reports', async () => {
	await render();

	expect(host.querySelector('.page-header .controls')?.children.length).toBe(0);
});

it('asks for the board ONCE on arrival, however many parts of the screen want it', async () => {
	await render();

	expect(mocks.board).toHaveBeenCalledTimes(1);
});

it('draws the panel before the board has answered, so its own list is not kept waiting', async () => {
	mocks.board.mockReturnValue(new Promise(() => {}));

	await render();

	expect(host.querySelector('.separator')).not.toBeNull();
});

it('asks again when something is decided, and only then', async () => {
	const { answered } = await import('$lib/organize/organize.svelte');
	await render();
	expect(mocks.board).toHaveBeenCalledTimes(1);

	answered.changed();
	flushSync();
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();

	expect(mocks.board).toHaveBeenCalledTimes(2);
});

it('asks only for its own queue and the tabs beside it on arrival when a board is held', async () => {
	mocks.at.params = { queue: 'duplicates' };
	const board = {
		queues: [
			queue(),
			queue({ name: 'duplicates', title: 'Near duplicates', group: 'alike' }),
			queue({ name: 'copies', title: 'Copies', group: 'alike' })
		],
		decisions: [],
		decided: 0
	};
	mocks.held.found = board;
	mocks.board.mockResolvedValue(board);

	await render();

	expect(mocks.only).toEqual([['duplicates', 'copies']]);
	expect(mocks.board).toHaveBeenCalledTimes(1);
});

it('asks again for its own queue and the tabs beside it when the library moves, not every queue', async () => {
	mocks.at.params = { queue: 'duplicates' };
	mocks.board.mockResolvedValue({
		queues: [
			queue(),
			queue({ name: 'duplicates', title: 'Near duplicates', group: 'alike' }),
			queue({ name: 'copies', title: 'Copies', group: 'alike' })
		],
		decisions: [],
		decided: 0
	});
	await render();
	expect(mocks.board).toHaveBeenCalledTimes(1);

	mocks.onLibrary?.();
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();

	expect(mocks.only).toEqual([['duplicates', 'copies']]);
});
