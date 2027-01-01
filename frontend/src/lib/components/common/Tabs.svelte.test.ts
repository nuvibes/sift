import { afterEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { goto } from '$app/navigation';
import { reactiveProps } from '$lib/design/testing.svelte';
import Tabs, { type TabChoice } from './Tabs.svelte';
import source from './Tabs.svelte?raw';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';

const pane = createRawSnippet<[string]>((id) => ({
	render: () => `<p data-pane="${id()}">The ${id()} pane</p>`
}));

const THREE: TabChoice[] = [
	{ id: 'about', label: 'About', count: 3 },
	{ id: 'media', label: 'Media', count: 8 },
	{ id: 'provenance', label: 'Provenance' }
];

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host?.remove();
});

function render(extra: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);

	const props = reactiveProps({
		tabs: THREE,
		value: 'about',
		label: 'File Info sections',
		pane,
		...extra
	});
	mounted = mount(Tabs, { target: host, props });
	flushSync();

	const triggers = () => [...host.querySelectorAll('[role="tab"]')] as HTMLButtonElement[];
	return {
		props,
		triggers,
		showing: () =>
			[...host.querySelectorAll('[role="tabpanel"]')]
				.filter((one) => !one.hasAttribute('inert'))
				.map((one) => one.textContent?.trim()),
		panes: () => [...host.querySelectorAll('[role="tabpanel"]')] as HTMLElement[],
		at: () => (host.querySelector('.panes') as HTMLElement | null)?.style.getPropertyValue('--at'),
		panesCrossed: () =>
			(host.querySelector('.panes') as HTMLElement | null)?.style.getPropertyValue('--panes'),
		pills: () => [...host.querySelectorAll('.rule')] as HTMLElement[],
		height: () =>
			(host.querySelector('.window') as HTMLElement | null)?.style.getPropertyValue('--tallest'),
		press: (label: string) => {
			triggers()
				.find((one) => one.textContent?.startsWith(label))
				?.click();
			flushSync();
		}
	};
}

describe('the strip', () => {
	it('is a tablist with a name, and says which tab is showing', () => {
		const drawn = render();

		expect(host.querySelector('[role="tablist"]')?.getAttribute('aria-label')).toBe(
			'File Info sections'
		);
		expect(drawn.triggers().map((one) => one.getAttribute('aria-selected'))).toEqual([
			'true',
			'false',
			'false'
		]);
	});

	it('draws a count where there is one and nothing where there is not', () => {
		const drawn = render();

		expect(drawn.triggers().map((one) => one.textContent?.trim())).toEqual([
			'About3',
			'Media8',
			'Provenance'
		]);
	});

	it('groups a count the way every other count on screen is grouped', () => {
		const drawn = render({ tabs: [{ id: 'done', label: 'Done', count: 12000 }], value: 'done' });

		expect(drawn.triggers()[0].querySelector('.count')?.textContent).toBe((12000).toLocaleString());
		expect(drawn.triggers()[0].querySelector('.count')?.textContent).not.toBe('12000');
	});

	it('keeps a tab with nothing behind it, and draws no count on it', () => {
		const drawn = render({ tabs: [...THREE.slice(0, 2), { id: 'p', label: 'P', count: 0 }] });

		expect(drawn.triggers()).toHaveLength(3);
		expect(drawn.triggers()[2].querySelector('.count')).toBeNull();
		expect(drawn.triggers()[2].textContent?.trim()).toBe('P');
		expect(drawn.triggers()[2].disabled).toBe(false);
	});

	it('ties each tab to the pane it opens', () => {
		const drawn = render();
		const controls = drawn.triggers()[0].getAttribute('aria-controls');

		expect(controls).toBeTruthy();
		expect(document.getElementById(controls!)?.getAttribute('aria-labelledby')).toBe(
			drawn.triggers()[0].id
		);
	});
});

describe('opening one', () => {
	it('shows one pane at a time and tells the caller which', () => {
		const onchange = vi.fn();
		const drawn = render({ onchange });

		expect(drawn.showing()).toEqual(['The about pane']);

		drawn.press('Media');

		expect(drawn.showing()).toEqual(['The media pane']);
		expect(onchange).toHaveBeenCalledWith('media');
	});

	it('does not open a tab that is arrowed past', () => {
		const onchange = vi.fn();
		const drawn = render({ onchange });
		drawn.triggers()[0].focus();

		drawn
			.triggers()[0]
			.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
		flushSync();

		expect(document.activeElement).toBe(drawn.triggers()[1]);
		expect(drawn.showing()).toEqual(['The about pane']);
		expect(onchange).not.toHaveBeenCalled();
	});

	it('opens the focused tab on Enter', () => {
		const drawn = render();
		drawn.triggers()[1].focus();

		drawn
			.triggers()[1]
			.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		flushSync();

		expect(drawn.showing()).toEqual(['The media pane']);
	});

	it('will not open a tab that is disabled', () => {
		const onchange = vi.fn();
		const drawn = render({
			tabs: [THREE[0], { ...THREE[1], disabled: true }, THREE[2]],
			onchange
		});

		drawn.press('Media');

		expect(drawn.showing()).toEqual(['The about pane']);
		expect(onchange).not.toHaveBeenCalled();
	});

	it('follows the value it is given', () => {
		const drawn = render();

		drawn.props.value = 'provenance';
		flushSync();

		expect(drawn.showing()).toEqual(['The provenance pane']);
	});
});

describe('the travel', () => {
	it('lays every pane out in a row and moves the row to the one showing', () => {
		const drawn = render();

		expect(drawn.panes().map((one) => one.textContent?.trim())).toEqual([
			'The about pane',
			'The media pane',
			'The provenance pane'
		]);
		expect(drawn.panes().some((one) => one.hasAttribute('hidden'))).toBe(false);
		expect(drawn.at()).toBe('0');

		drawn.props.value = 'provenance';
		flushSync();

		expect(drawn.at()).toBe('2');
	});

	it('takes the panes that are not showing out of reach and out of what is read out', () => {
		const drawn = render();

		const marks = drawn
			.panes()
			.map((one) => [one.hasAttribute('inert'), one.getAttribute('aria-hidden')]);

		expect(marks).toEqual([
			[false, null],
			[true, 'true'],
			[true, 'true']
		]);
	});

	it('spends a panel of time on every panel it crosses', () => {
		const drawn = render();

		drawn.props.value = 'media';
		flushSync();

		expect(drawn.panesCrossed()).toBe('1');

		drawn.props.value = 'about';
		flushSync();
		drawn.props.value = 'provenance';
		flushSync();

		expect(drawn.at()).toBe('2');
		expect(drawn.panesCrossed()).toBe('2');
	});

	it('leaves the window at the start for a value naming no tab', () => {
		const drawn = render({ value: 'nothing-here' });

		expect(drawn.at()).toBe('0');
	});

	it('lifts ONE segment of the strip and moves that one, rather than lighting another', () => {
		const drawn = render();

		expect(drawn.pills()).toHaveLength(1);
		expect(drawn.pills()[0].closest('[role="tablist"]')).not.toBeNull();
		expect(drawn.pills()[0].getAttribute('aria-hidden')).toBe('true');

		drawn.press('Provenance');

		expect(drawn.pills()).toHaveLength(1);
		expect(drawn.at()).toBe('2');
		expect(drawn.panesCrossed()).toBe('2');
	});

	it('draws no highlight at all while no tab is the one showing', () => {
		const drawn = render({ value: 'nothing-here' });

		expect(drawn.pills()).toHaveLength(0);
	});

	it('tells the strip how many tabs are sharing it out', () => {
		const drawn = render();
		const strip = host.querySelector('[role="tablist"]') as HTMLElement;

		expect(strip.style.getPropertyValue('--tabs')).toBe('3');
		expect(drawn.pills()[0].parentElement).toBe(strip);
	});
});

describe('how tall the window is', () => {
	function paneHeights(by: Record<string, number>) {
		return vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
			this: Element
		) {
			const found = Object.keys(by).find((id) => this.querySelector(`[data-pane="${id}"]`));
			return { height: found === undefined ? 0 : by[found] } as DOMRect;
		});
	}

	it('is the tallest pane, and does not move when another tab is opened', () => {
		const answering = paneHeights({ about: 120, media: 300, provenance: 40 });
		try {
			const drawn = render();

			expect(drawn.height()).toBe('300px');

			drawn.press('Media');
			expect(drawn.height()).toBe('300px');

			drawn.press('Provenance');
			expect(drawn.height()).toBe('300px');
		} finally {
			answering.mockRestore();
		}
	});

	it('leaves out a pane that says it scrolls, and caps that pane at the rest', () => {
		const answering = paneHeights({ about: 120, media: 300, provenance: 4000 });
		try {
			const drawn = render({
				tabs: [THREE[0], THREE[1], { ...THREE[2], scrolls: true }]
			});

			expect(drawn.height()).toBe('300px');
			expect(
				[...host.querySelectorAll('.pane')].map((one) => one.classList.contains('bounded'))
			).toEqual([false, false, true]);
		} finally {
			answering.mockRestore();
		}
	});

	it('is as tall as the pane showing where the page is the one scroll', () => {
		const answering = paneHeights({ about: 120, media: 300, provenance: 4000 });
		try {
			const drawn = render({
				tabs: [THREE[0], THREE[1], { ...THREE[2], scrolls: true }],
				fits: true
			});
			expect(drawn.height()).toBe('120px');
			expect(host.querySelector('.pane.bounded')).toBeNull();
		} finally {
			answering.mockRestore();
		}
	});

	it('measures every pane where every one of them scrolls', () => {
		const answering = paneHeights({ about: 120, media: 300, provenance: 40 });
		try {
			const drawn = render({ tabs: THREE.map((one) => ({ ...one, scrolls: true })) });

			expect(drawn.height()).toBe('300px');
		} finally {
			answering.mockRestore();
		}
	});

	it('keeps the laid-out height of a pane that was measured while it was drawn smaller', () => {
		const answering = paneHeights({ about: 264, media: 100, provenance: 40 });
		const Observer = globalThis.ResizeObserver;
		const callbacks: ResizeObserverCallback[] = [];
		globalThis.ResizeObserver = class {
			constructor(callback: ResizeObserverCallback) {
				callbacks.push(callback);
			}
			observe() {}
			unobserve() {}
			disconnect() {}
		} as unknown as typeof ResizeObserver;
		try {
			const drawn = render();
			expect(drawn.height()).toBe('264px');

			const about = host.querySelector('[data-pane="about"]')?.closest('.pane');
			const report = [{ target: about, borderBoxSize: [{ blockSize: 300, inlineSize: 800 }] }];
			callbacks.at(-1)?.(report as never, {} as ResizeObserver);
			flushSync();

			expect(drawn.height()).toBe('300px');
		} finally {
			globalThis.ResizeObserver = Observer;
			answering.mockRestore();
		}
	});

	it('says nothing at all until something has been measured', () => {
		const drawn = render({ tabs: [] });

		expect(drawn.height()).toBe('');
	});
});

describe('the segmented look', () => {
	afterEach(() => removeStyles());

	function strip(look?: 'segmented') {
		render({ size: 'panel', ...(look ? { look } : {}) });
		const root = host.querySelector('.panes') as HTMLElement;
		applyStyles(source, root);
		const track = host.querySelector('[role="tablist"]') as HTMLElement;
		const tab = host.querySelector('[role="tab"]') as HTMLElement;
		return { track, tab, pill: host.querySelector('.pill'), rule: host.querySelector('.rule') };
	}

	it('sinks the strip into a track and lifts the tab showing on a segment', () => {
		const drawn = strip('segmented');

		expect(drawn.rule).toBeNull();
		expect(drawn.pill?.getAttribute('aria-hidden')).toBe('true');
		expect(getComputedStyle(drawn.track).background).toBe('var(--sift-surface-1)');
		expect(getComputedStyle(drawn.pill as Element).background).toBe('var(--sift-surface-4)');
		expect(getComputedStyle(drawn.tab).position).toBe('relative');
	});

	it('leaves every other tab row on the rule', () => {
		const drawn = strip();

		expect(drawn.pill).toBeNull();
		expect(drawn.rule).not.toBeNull();
		expect(getComputedStyle(drawn.track).background).toBe('');
	});
});

describe('the travelling rule on a row of addresses', () => {
	const PAGES = ['files', 'sets', 'loops', 'tags', 'sites'].map((id) => ({
		id,
		label: id,
		href: `/x?show=${id}`
	}));

	function row(current: string) {
		host = document.createElement('div');
		document.body.append(host);
		const props = reactiveProps({ tabs: PAGES, current, label: 'What to show' });
		mounted = mount(Tabs, { target: host, props });
		flushSync();
		const under = () => host.querySelector<HTMLElement>('.under');
		return { props, under };
	}

	it('replaces the history entry on a press, so one Back leaves the screen', () => {
		row('files');
		const links = [...host.querySelectorAll<HTMLAnchorElement>('a.tab')];
		expect(links).toHaveLength(PAGES.length);
		vi.mocked(goto).mockClear();
		const press = (init: MouseEventInit = {}) => {
			const click = new MouseEvent('click', { bubbles: true, cancelable: true, ...init });
			links[3].dispatchEvent(click);
			return click;
		};

		expect(press().defaultPrevented).toBe(true);
		expect(goto).toHaveBeenCalledExactlyOnceWith('/x?show=tags', { replace: true });

		window.addEventListener('click', (event) => event.preventDefault(), { once: true });
		press({ ctrlKey: true });
		expect(goto).toHaveBeenCalledOnce();
	});

	it('crosses the tabs between, at one pace per tab', () => {
		const { props, under } = row('files');
		expect(under(), 'no rule drawn under the tab showing').not.toBeNull();
		expect(under()!.style.getPropertyValue('--crossed')).toBe('0');

		props.current = 'tags';
		flushSync();
		expect(under()!.style.getPropertyValue('--crossed')).toBe('3');
	});

	it('moves with its tab when the tab changes width inside a row that does not', () => {
		const Observer = globalThis.ResizeObserver;
		const watched: { callback: ResizeObserverCallback; targets: Element[] }[] = [];
		globalThis.ResizeObserver = class {
			private readonly own: { callback: ResizeObserverCallback; targets: Element[] };
			constructor(callback: ResizeObserverCallback) {
				this.own = { callback, targets: [] };
				watched.push(this.own);
			}
			observe(target: Element) {
				this.own.targets.push(target);
			}
			unobserve() {}
			disconnect() {}
		} as unknown as typeof ResizeObserver;
		try {
			const { under } = row('tags');
			const lit = host.querySelector<HTMLElement>('.tab.here')!;
			const watching = watched.find((one) => one.targets.includes(lit));
			expect(watching, 'nothing watches the tab showing').toBeDefined();
			for (const tab of host.querySelectorAll('.tab')) expect(watching!.targets).toContain(tab);

			Object.defineProperty(lit, 'offsetLeft', { configurable: true, value: 40 });
			watching!.callback([], {} as ResizeObserver);
			flushSync();
			expect(under()!.style.getPropertyValue('--x')).toBe('40px');
			expect(under()!.style.getPropertyValue('--crossed')).toBe('0');
		} finally {
			globalThis.ResizeObserver = Observer;
		}
	});

	it('travels from where the last copy of the row left it, for a row drawn afresh', async () => {
		row('files');
		unmount(mounted!);
		mounted = null;
		host.remove();

		const { under } = row('sites');
		await Promise.resolve();
		await Promise.resolve();
		flushSync();
		expect(under()!.style.getPropertyValue('--crossed')).toBe('4');
	});
});

describe('the pace of a move', () => {
	const pace = source.slice(
		source.indexOf('--pace: calc('),
		source.indexOf('.under {\n\t\t--crossed-tabs')
	);

	it('is one rule for the rule, the pill and the rail', () => {
		expect(source).toMatch(/\.under,\s*\.rule,\s*\.pill,\s*\.rail \{\s*--pace: calc\(/);
		expect(source.match(/var\(--pace\) var\(--ease\)/g)).toHaveLength(5);
	});

	it('grows with the distance and stops at the slow duration', () => {
		expect(pace).toContain('var(--dur-fast) + (var(--crossed-tabs) - 1) * var(--dur-instant) / 2');
		expect(pace).toContain('var(--dur-slow)');
	});

	it('is nothing for a move of nothing', () => {
		expect(pace).toContain('min(var(--crossed-tabs), 1) *');
	});

	it('does not multiply a whole duration by the tabs crossed', () => {
		expect(source).not.toMatch(/calc\(var\(--(?:crossed|panes)[^)]*\) \* var\(--dur-fast\)\)/);
	});
});
