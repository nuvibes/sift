import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import contextMenuItem from '$lib/components/common/ContextMenuItem.svelte?raw';
import Rail from './Rail.svelte';
import source from './Rail.svelte?raw';
import { imports } from '$lib/library/imports.svelte';
import codepoints from '$lib/generated/icon-codepoints.json';
import { rail } from './rail-state.svelte';
import { noServerAt } from '../../../test-setup';

noServerAt('/api/downloads/seen');

const presses = vi.hoisted(() => ({ asked: [] as boolean[], answer: Promise.resolve() }));
vi.mock('./turbo-mode', async (original) => ({
	...(await original<typeof import('./turbo-mode')>()),
	pressTurboMode: vi.fn(async (on: boolean) => {
		presses.asked.push(on);
		await presses.answer;
	})
}));

const mocks = vi.hoisted(() => ({
	session: { isAdmin: true, isSignedIn: true },
	saved: { items: [] as { id: string; name: string; query: string }[], ensure: () => {} }
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/search/saved-searches.svelte', () => ({ savedSearches: mocks.saved }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { url: new URL('http://localhost/browse') }
}));

let host: HTMLElement;

afterEach(() => {
	imports.busy = 0;
	imports.downloading = 0;
	imports.waitingForCookies = 0;
	imports.expiredCookies = 0;
	imports.downloadFailed = false;
	imports.downloadSucceeded = false;
	imports.queue = null;
	imports.tasks = null;
	presses.asked = [];
	presses.answer = Promise.resolve();
	mocks.session.isAdmin = true;
	mocks.saved.items = [];
	rail.reset();
	rail.editing = false;
	host?.remove();
});

function render() {
	host = document.createElement('div');
	document.body.append(host);
	mount(Rail, { target: host });
	flushSync();
	return host;
}

function glyphOf(href: string): HTMLElement {
	const link = host.querySelector(`a[href="${href}"]`) as HTMLElement;
	return link.querySelector('.glyph') as HTMLElement;
}

function glyphChar(href: string): string {
	return (glyphOf(href).querySelector('.icon') as HTMLElement).textContent ?? '';
}

describe('the busy gear on Settings', () => {
	it('is still when there is nothing to do', () => {
		imports.working = 0;
		render();

		expect(glyphOf('/settings').className).not.toContain('working');
	});

	it('turns while there is background work', () => {
		render();

		imports.working = 3;
		flushSync();

		expect(glyphOf('/settings').className).toContain('working');
	});

	it('turns for work that brings nothing in, which is most of it', () => {
		render();
		imports.busy = 0;
		imports.downloading = 0;
		imports.working = 200;
		flushSync();

		expect(glyphOf('/settings').className).toContain('working');
	});

	it('stops when the queue empties', () => {
		render();
		imports.working = 1;
		flushSync();

		imports.working = 0;
		flushSync();

		expect(glyphOf('/settings').className).not.toContain('working');
	});

	it('does not turn for a download alone: that is the Downloads item now', () => {
		render();
		imports.busy = 1;
		imports.downloading = 1;
		imports.working = 0;
		flushSync();

		expect(glyphOf('/settings').className).not.toContain('working');
	});
});

describe('the Downloads row while a download fetches', () => {
	it('keeps its own glyph, still, and nothing in the rail turns for it', () => {
		render();
		const idle = glyphChar('/downloads');

		imports.busy = 1;
		imports.downloading = 1;
		flushSync();

		expect(glyphOf('/downloads').className).not.toContain('working');
		expect(glyphChar('/downloads')).toBe(idle);
		expect(host.querySelectorAll('.glyph.working')).toHaveLength(0);
	});

	it('still says so to a screen reader, and keeps its count of Sites waiting for cookies', () => {
		render();
		imports.downloading = 1;
		imports.waitingForCookies = 2;
		flushSync();

		const link = host.querySelector('a[href="/downloads"]') as HTMLElement;
		expect(link.getAttribute('aria-label')).toContain('downloading');
		expect(link.querySelector('.wanted')?.textContent).toBe('2');
	});
});

function queuePage(facts: {
	running: number;
	stepping_back: boolean;
	turbo_mode: boolean;
	step_back_for?: 'input' | 'others';
}) {
	return {
		running: facts.running,
		stepping_back: facts.stepping_back,
		turbo_mode: facts.turbo_mode,
		step_back_for: facts.step_back_for ?? null
	} as unknown as NonNullable<typeof imports.queue>;
}

function turboModeButton(): HTMLButtonElement | null {
	return host.querySelector('.turbo-mode button');
}

describe('the leaf and the bolt above the rule', () => {
	it('draws the leaf, not pressed, while tasks run on fewer workers because the device is in use', () => {
		render();
		imports.queue = queuePage({ running: 4, stepping_back: true, turbo_mode: false });
		flushSync();

		const button = turboModeButton();
		expect(button).not.toBeNull();
		expect(button?.getAttribute('aria-pressed')).toBe('false');
		expect(button?.getAttribute('aria-label')).toBe('Turbo mode');
		const footer = host.querySelector('.group.footer') as HTMLElement;
		const rule = footer.querySelector('.rail-rule') as HTMLElement;
		const holder = footer.querySelector('.turbo-mode') as HTMLElement;
		expect(holder.compareDocumentPosition(rule) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
	});

	it('keeps its room for an admin before the leaf comes, so no row moves as it does', () => {
		render();
		const rows = () => [...(host.querySelector('.footer') as HTMLElement).children];
		const before = rows();
		const [room] = before;
		expect(room?.className).toContain('turbo-mode');
		expect(turboModeButton()).toBeNull();
		applyStyles(source, room);
		expect(getComputedStyle(room as HTMLElement).minBlockSize).toBe(
			'calc(var(--control-height) + var(--space-2))'
		);
		removeStyles();

		imports.queue = queuePage({ running: 4, stepping_back: true, turbo_mode: false });
		flushSync();

		expect(turboModeButton()).not.toBeNull();
		expect(rows()).toEqual(before);
	});

	it('keeps no room for a guest, who is never shown the leaf', () => {
		mocks.session.isAdmin = false;
		render();
		expect(host.querySelector('.turbo-mode')).toBeNull();
	});

	it("draws the leaf in the app's client mode as in a browser: nothing reads the window", () => {
		(window as { sift?: unknown }).sift = { isDesktop: true, localHardware: async () => ({}) };
		try {
			render();
			imports.queue = queuePage({ running: 4, stepping_back: true, turbo_mode: false });
			flushSync();
			expect(turboModeButton()).not.toBeNull();
		} finally {
			delete (window as { sift?: unknown }).sift;
		}
	});

	it('draws the bolt, pressed, while turbo mode runs although the device is in use', () => {
		render();
		imports.queue = queuePage({ running: 8, stepping_back: false, turbo_mode: true });
		flushSync();

		expect(turboModeButton()?.getAttribute('aria-pressed')).toBe('true');
		const bolt = turboModeButton()?.textContent;
		expect(bolt?.trim()).toBe(String.fromCodePoint(parseInt(codepoints.bolt_boost, 16)));
		imports.queue = queuePage({ running: 8, stepping_back: true, turbo_mode: false });
		flushSync();
		expect(turboModeButton()?.textContent).not.toBe(bolt);
	});

	it('dims the leaf in eco mode for other programs, and only then', () => {
		render();
		imports.queue = queuePage({
			running: 4,
			stepping_back: true,
			turbo_mode: false,
			step_back_for: 'others'
		});
		flushSync();
		expect(turboModeButton()?.className).toContain('dimmed');
		for (const page of [
			queuePage({ running: 4, stepping_back: true, turbo_mode: false, step_back_for: 'input' }),
			queuePage({ running: 4, stepping_back: false, turbo_mode: true, step_back_for: 'others' })
		]) {
			imports.queue = page;
			flushSync();
			expect(turboModeButton()?.className).not.toContain('dimmed');
		}
		const at = source.indexOf('.turbo-mode :global(.btn.ghost.rail-turbo-mode.dimmed .icon) {');
		expect(source.slice(at, source.indexOf('}', at))).toContain(
			'opacity: var(--disabled-opacity);'
		);
	});

	it('draws the bolt yellow on the bare ground, its circle only under the pointer', () => {
		const at = source.indexOf(
			".turbo-mode :global(.btn.ghost.rail-turbo-mode[aria-pressed='true']:hover:not(:disabled)) {"
		);
		expect(at, 'the pressed rule moved').toBeGreaterThan(-1);
		const body = source.slice(at, source.indexOf('}', at));
		expect(body).toContain('--btn-ground: transparent;');
		expect(body).toContain('color: var(--sift-warn);');
		expect(source).not.toMatch(
			/rail-turbo-mode\[aria-pressed='true'\]\)\s*\{[^}]*background-color/
		);
	});

	it('presses for turbo mode from the leaf and steps back from the bolt', async () => {
		let answer = () => {};
		presses.answer = new Promise<void>((done) => (answer = done));
		render();
		imports.queue = queuePage({ running: 4, stepping_back: true, turbo_mode: false });
		flushSync();
		turboModeButton()?.click();
		turboModeButton()?.click();
		flushSync();
		expect(presses.asked).toEqual([true]);
		expect(turboModeButton()?.disabled).toBe(false);
		expect(turboModeButton()?.className).not.toContain('dimmed');
		answer();
		await presses.answer;
		await Promise.resolve();

		imports.queue = queuePage({ running: 8, stepping_back: false, turbo_mode: true });
		flushSync();
		turboModeButton()?.click();
		flushSync();
		expect(presses.asked).toEqual([true, false]);
	});

	it('draws nothing with no tasks running, or with nobody at the device', () => {
		render();
		imports.queue = queuePage({ running: 0, stepping_back: true, turbo_mode: false });
		flushSync();
		expect(turboModeButton()).toBeNull();

		imports.queue = queuePage({ running: 12, stepping_back: false, turbo_mode: false });
		flushSync();
		expect(turboModeButton()).toBeNull();
	});

	it('is not offered to a guest, whose window never reads the queue', () => {
		mocks.session.isAdmin = false;
		render();
		imports.queue = queuePage({ running: 4, stepping_back: true, turbo_mode: false });
		flushSync();
		expect(turboModeButton()).toBeNull();
	});

	it('keeps its place on the icons-only rail', () => {
		rail.collapsed = true;
		try {
			render();
			imports.queue = queuePage({ running: 4, stepping_back: true, turbo_mode: false });
			flushSync();
			expect(host.querySelector('nav.rail')?.className).toContain('collapsed');
			expect(turboModeButton()).not.toBeNull();
		} finally {
			rail.collapsed = false;
		}
	});
});

describe('what the rail contains, and in what order', () => {
	it('lists the ways of looking, in the order they were chosen', () => {
		render();

		const hrefs = [...host.querySelectorAll('nav a.item')].map((link) => link.getAttribute('href'));

		expect(hrefs).toEqual([
			'/browse',
			'/people',
			'/sites',
			'/collections',
			'/photo-sets',
			'/tags',
			'/songs',
			'/loops',
			'/favorites',
			'/theater',
			'/organize',
			'/downloads',
			'/swap',
			'/hidden',
			'/insights',
			'/settings',
			'/recent'
		]);
	});

	it('draws the rule between Theater and Organize', () => {
		render();

		const hrefsIn = (selector: string) =>
			[...host.querySelectorAll(`${selector} a.item`)].map((link) => link.getAttribute('href'));
		expect(hrefsIn('.group:not(.footer)').at(-1)).toBe('/theater');
		expect(hrefsIn('.group.footer')[0]).toBe('/organize');
	});

	it('keeps Library and Jobs out of it entirely', () => {
		render();

		expect(host.querySelector('a[href="/library"]')).toBeNull();
		expect(host.querySelector('a[href="/jobs"]')).toBeNull();
	});

	it('puts the divider above the bottom group rather than between two admin blocks', () => {
		render();

		const divider = host.querySelector('.rail-rule');
		expect(divider).not.toBeNull();
		expect(divider?.parentElement?.className).toContain('footer');
	});
});

describe('the rail at the width of a snapped window', () => {
	afterEach(() => vi.unstubAllGlobals());

	function windowOf(width: number): void {
		vi.stubGlobal('matchMedia', (query: string) => {
			const min = /min-width:\s*(\d+)px/.exec(query);
			const max = /max-width:\s*(\d+)px/.exec(query);
			const matches =
				(min === null || width >= Number(min[1])) && (max === null || width <= Number(max[1]));
			return {
				matches,
				media: query,
				addEventListener: () => {},
				removeEventListener: () => {}
			};
		});
	}

	it('keeps every row, Theater included, and draws them icon-only', () => {
		windowOf(960);
		render();

		const hrefs = [...host.querySelectorAll('nav a.item')].map((link) => link.getAttribute('href'));
		expect(hrefs).toContain('/theater');
		expect(hrefs).toHaveLength(17);
		expect(host.querySelector('nav.rail')?.classList.contains('collapsed')).toBe(true);
	});
});

describe('the rail a guest is shown', () => {
	it('offers Settings but not the admin destinations beside it', () => {
		mocks.session.isAdmin = false;
		render();

		expect(host.querySelector('a[href="/settings"]')).not.toBeNull();
		expect(host.querySelector('a[href="/downloads"]')).toBeNull();
		expect(host.querySelector('a[href="/hidden"]')).not.toBeNull();
	});

	it('does not offer Organize, which is the admin decides what the library says', () => {
		mocks.session.isAdmin = false;
		render();

		expect(host.querySelector('a[href="/organize"]')).toBeNull();
	});

	it("leaves a link dropped on Favorites to the window, which says it is an admin's", () => {
		const zone = () => host.querySelector('a[href="/favorites"]')?.closest('[data-drop-zone]');
		render();
		expect(zone(), 'an admin drops a link on Favorites').toBeTruthy();
		host.remove();

		mocks.session.isAdmin = false;
		render();

		expect(zone()).toBeFalsy();
	});
});

describe('what the arrangement does to the rail', () => {
	it('draws the rows in the arrangement, not in the order they are declared', () => {
		rail.nudge('favorites', -1);
		render();

		const hrefs = [...host.querySelectorAll('nav a.item')].map((link) => link.getAttribute('href'));

		expect(hrefs.indexOf('/favorites')).toBeLessThan(hrefs.indexOf('/loops'));
	});

	it('leaves out a row that has been put away', () => {
		rail.hide('tags');
		render();

		expect(host.querySelector('a[href="/tags"]')).toBeNull();
		expect(host.querySelector('a[href="/browse"]')).not.toBeNull();
	});

	it('draws a row on the side of the rule it was moved to', () => {
		rail.placeInRegion('tags', 'below');
		render();

		const footer = host.querySelector('.footer') as HTMLElement;
		expect(footer.querySelector('a[href="/tags"]')).not.toBeNull();
	});
});

describe('rearranging is a mode, and it is off', () => {
	it('so no row can be dragged until it is asked for', () => {
		render();

		const links = [...host.querySelectorAll('nav a.item')];
		expect(links.length).toBeGreaterThan(0);
		for (const link of links) expect(link.getAttribute('draggable')).toBe('false');
	});

	it('and there is nothing offering to put a row away', () => {
		render();

		expect(host.querySelector('.put-away')).toBeNull();
	});

	it('until the mode is on, and then every row can be picked up', () => {
		render();

		rail.editing = true;
		flushSync();

		for (const link of host.querySelectorAll('nav a.item')) {
			expect(link.getAttribute('draggable')).toBe('true');
		}
	});

	it('and every row but Settings offers to be put away', () => {
		render();

		rail.editing = true;
		flushSync();

		const labels = [...host.querySelectorAll('.put-away')].map((button) =>
			button.getAttribute('aria-label')
		);
		expect(labels).toContain('Hide Browse');
		expect(labels).not.toContain('Hide Settings');
	});

	it('and there is a way out of it that does not need a keyboard', () => {
		render();

		rail.editing = true;
		flushSync();

		const done = host.querySelector('.done') as HTMLButtonElement;
		expect(done).not.toBeNull();

		done.click();
		flushSync();

		expect(rail.editing).toBe(false);
		expect(host.querySelector('.put-away')).toBeNull();
	});
});

describe('the searches somebody kept', () => {
	const search = (id: string, name: string, query = 'q=beach') => ({ id, name, query });

	it('are not on the rail at all', () => {
		mocks.saved.items = [search('one', 'Beaches'), search('two', 'Long ones')];

		const host = render();

		expect(host.querySelector('.saved')).toBeNull();
		expect(host.textContent).not.toContain('Beaches');
		expect(host.textContent).not.toContain('Long ones');
	});
});

describe('the Sites asking for cookies', () => {
	it('counts the downloads waiting and the Sites whose cookies ran out', () => {
		imports.waitingForCookies = 2;
		imports.expiredCookies = 1;

		render();

		const row = host.querySelector('a[href="/downloads"]') as HTMLElement;
		expect(row.querySelector('.wanted')?.textContent).toBe('3');
	});

	it('says so in the label, for anybody who cannot see the colour', () => {
		imports.waitingForCookies = 1;

		render();

		const row = host.querySelector('a[href="/downloads"]') as HTMLElement;
		expect(row.getAttribute('aria-label')).toBe('Downloads, 1 waiting for cookies');
	});

	it('says nothing when no Site is asking for anything', () => {
		render();

		const row = host.querySelector('a[href="/downloads"]') as HTMLElement;
		expect(row.querySelector('.wanted')).toBeNull();
		expect(row.getAttribute('aria-label')).toBe('Downloads');
	});

	it('stays while another download fetches, which draws nothing of its own', () => {
		imports.downloading = 1;
		imports.waitingForCookies = 1;

		render();

		const row = host.querySelector('a[href="/downloads"]') as HTMLElement;
		expect(row.querySelector('.glyph.working'), 'the glyph turned').toBeNull();
		expect(row.querySelector('.status'), 'a running download lit a dot').toBeNull();
		expect(row.querySelector('.wanted')?.textContent).toBe('1');
	});
});

describe('the Downloads row marks its outcomes as seen', () => {
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}

	let instance: ReturnType<typeof mount> | null = null;

	afterEach(() => {
		if (instance) unmount(instance);
		instance = null;
		document.body.innerHTML = '';
	});

	function mountRail() {
		host = document.createElement('div');
		document.body.append(host);
		instance = mount(Rail, { target: host });
		flushSync();
	}

	const words = (row: Element) => (row.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();

	async function openMenuOf(id: string): Promise<HTMLElement[]> {
		const trigger = host
			.querySelector(`a[data-rail-row="${id}"]`)
			?.closest('[data-context-menu-trigger]');
		expect(trigger, `no right-click target around the ${id} row`).toBeTruthy();
		trigger?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true }));
		let rows: HTMLElement[] = [];
		await vi.waitFor(
			() => {
				rows = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
				expect(rows.map(words)).toContain('Move up');
			},
			{ timeout: 5000 }
		);
		return rows;
	}

	const markRow = (rows: HTMLElement[]) =>
		rows.find((row) => words(row).startsWith('Mark downloads as seen'));

	it('is on the Downloads menu, above the arranging, and on no other row', async () => {
		imports.downloadSucceeded = true;
		mountRail();

		const rows = await openMenuOf('downloads');
		const labels = rows.map(words);
		expect(labels[0]).toBe('Mark downloads as seen');
		expect(labels.indexOf('Mark downloads as seen')).toBeLessThan(labels.indexOf('Move up'));
		expect(
			document.querySelector('.ui-menu .menu-separator'),
			'nothing sets it apart'
		).not.toBeNull();

		if (instance) unmount(instance);
		instance = null;
		document.body.innerHTML = '';
		mountRail();
		expect(markRow(await openMenuOf('browse'))).toBeUndefined();
	});

	it.each([
		['the dot is out', () => {}],
		['a download is still running', () => (imports.downloading = 1)]
	])('is refused, saying why, while %s', async (_when, arrange) => {
		arrange();
		mountRail();

		const row = markRow(await openMenuOf('downloads'));
		expect(row, 'the row vanished rather than being refused').toBeTruthy();
		expect(row?.hasAttribute('data-disabled')).toBe(true);
		expect(words(row as HTMLElement)).toContain('Nothing new');
	});

	it('puts the dot out when chosen, and leaves every download where it is', async () => {
		imports.downloadFailed = true;
		mountRail();
		expect(host.querySelector('a[href="/downloads"] .status-error')).not.toBeNull();

		const row = markRow(await openMenuOf('downloads'));
		expect(row?.hasAttribute('data-disabled')).toBe(false);
		expect(words(row as HTMLElement)).not.toContain('Nothing new');
		row?.click();
		flushSync();

		expect(imports.downloadStatus).toBe('none');
		expect(host.querySelector('a[href="/downloads"] .status')).toBeNull();
	});
});

describe('a row of the rail', () => {
	afterEach(removeStyles);

	it("is dressed by the rail alone: a menu row's rule does not reach it", () => {
		const row = render().querySelector('a.item') as HTMLElement;

		applyStyles(contextMenuItem);
		expect(getComputedStyle(row).display).not.toBe('flex');

		applyStyles(source, row);
		expect(getComputedStyle(row).display).toBe('flex');
		expect(getComputedStyle(row).userSelect).toBe('none');
	});
});
