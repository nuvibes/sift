import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import StageBar from './StageBar.svelte';
import stageBarSource from './StageBar.svelte?raw';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { reactiveProps } from '$lib/design/testing.svelte';

const words = (text: string) => createRawSnippet(() => ({ render: () => `<span>${text}</span>` }));

let host: HTMLDivElement;
let mounted: Record<string, unknown> | null = null;

function draw(props: Record<string, unknown>) {
	mounted = mount(StageBar, {
		target: host,
		props: {
			open: true,
			label: 'Wall controls',
			children: words('controls'),
			...props
		}
	}) as Record<string, unknown>;
	flushSync();
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	host.remove();
});

it('is a region rather than a dialog, so nothing behind it is blocked', () => {
	draw({});

	const bar = host.querySelector('.stage-bar');
	expect(bar?.getAttribute('role')).toBe('region');
	expect(bar?.getAttribute('aria-label')).toBe('Wall controls');
});

it('draws nothing at all when it is shut, rather than an empty strip', () => {
	draw({ open: false });

	expect(host.querySelector('.stage-bar')).toBeNull();
});

it('is unreachable while it is quiet, not merely invisible', () => {
	draw({ quiet: true });

	const bar = host.querySelector('.stage-bar');
	expect(bar, 'quiet is not the same as shut: it stays mounted').not.toBeNull();
	// quirk: Svelte sets inert as a property, and jsdom has no inert, so an attribute check always says false
	expect((bar as HTMLElement).inert).toBe(true);
	expect(bar?.getAttribute('aria-hidden')).toBe('true');
});

it('is reachable again the moment it is not quiet', () => {
	draw({});

	const bar = host.querySelector('.stage-bar');
	expect((bar as HTMLElement).inert).toBeFalsy();
	expect(bar?.getAttribute('aria-hidden')).toBe('false');
});

it('is visible immediately on the way up, so the Tab that raises it can enter it', () => {
	const source = stageBarSource.replace(/\t/g, '');
	expect(source, 'the bar stayed hidden while it faded in').toContain(
		'transition:\ntranslate var(--dur-slow) var(--ease),\nopacity var(--dur-slow) var(--ease),\ninset-inline-start var(--dur-base) var(--ease);\n}'
	);
	expect(source).toContain('visibility var(--dur-slow) var(--ease-in);');
});

it('puts the picker before the controls, because they are read in that order', () => {
	draw({ lead: words('cell two') });

	const inside = [...(host.querySelector('.stage-bar')?.children ?? [])].map(
		(one) => one.className.toString().split(' ')[0]
	);
	expect(inside).toEqual(['lead', 'controls']);
});

it('leaves the picker out entirely when there is nothing to pick between', () => {
	draw({});

	expect(host.querySelector('.lead')).toBeNull();
	expect(host.querySelector('.controls')).not.toBeNull();
});

it('reports the room it takes including its own hairlines', () => {
	const source = readFileSync(resolve('src/lib/components/theater/StageBar.svelte'), 'utf8');
	expect(source).toContain('bind:offsetHeight={tall}');
	expect(source, 'the bar went back to reporting its content box').not.toContain(
		'bind:clientHeight'
	);
});

it('stands the picker in the transport row, which the controls share', () => {
	draw({ lead: words('picker') });
	const bar = host.querySelector('.stage-bar') as HTMLElement;
	applyStyles(stageBarSource, bar);
	expect(getComputedStyle(bar).gridTemplateRows).toContain('[transport]');
	const lead = host.querySelector('.lead') as HTMLElement;
	expect(getComputedStyle(lead).gridRow).toBe('transport');
	const controls = host.querySelector('.controls') as HTMLElement;
	expect(getComputedStyle(controls).gridTemplateRows).toBe('subgrid');
	expect(getComputedStyle(controls).gridRow).toBe('1 / -1');
	removeStyles();
});

it('gives the transport the same gap on both sides', () => {
	const row = createRawSnippet(() => ({
		render: () =>
			'<div class="bar player-bar"><div class="row"></div><div class="row phone"></div></div>'
	}));
	draw({ children: row });
	applyStyles(stageBarSource, host.querySelector('.stage-bar'));
	const [wide, phone] = [...host.querySelectorAll('.row')] as HTMLElement[];
	expect(getComputedStyle(wide).gridTemplateColumns).toBe(
		'minmax(0, max-content) auto minmax(0, max-content)'
	);
	expect(getComputedStyle(wide).columnGap).toBe('var(--space-8)');
	expect(getComputedStyle(phone).gridTemplateColumns).not.toContain('max-content');
	removeStyles();
});

it('tells its caller the widest its contents can grow, inside its own padding and edge', () => {
	const real = window.getComputedStyle.bind(window);
	const edges: Record<string, string> = {
		paddingLeft: '12px',
		paddingRight: '12px',
		borderLeftWidth: '1px',
		borderRightWidth: '1px'
	};
	vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(function (this: Element) {
		return this.classList.contains('widest') ? 500 : 0;
	});
	vi.spyOn(window, 'getComputedStyle').mockImplementation((element, pseudo) => {
		const style = real(element, pseudo);
		if (!element.classList.contains('stage-bar')) return style;
		return new Proxy(style, {
			get: (target, key) =>
				typeof key === 'string' && key in edges ? edges[key] : target[key as never]
		});
	});
	try {
		const props = reactiveProps({
			open: true,
			label: 'Wall controls',
			children: words('x'),
			room: 0
		});
		mounted = mount(StageBar, { target: host, props }) as Record<string, unknown>;
		flushSync();
		expect(props.room).toBe(474);
	} finally {
		vi.restoreAllMocks();
	}
});

it('keeps the room something standing at one end takes, and moves over by half of it', () => {
	draw({ aside: 300, asideAt: 'start' });
	const bar = host.querySelector('.stage-bar') as HTMLElement;
	expect(bar.style.getPropertyValue('--aside')).toBe('calc(300px + var(--space-3))');
	expect(bar.classList.contains('aside-start')).toBe(true);
	const widest = host.querySelector('.widest') as HTMLElement;
	expect(widest.style.getPropertyValue('--aside')).toBe('calc(300px + var(--space-3))');

	const source = readFileSync(resolve('src/lib/components/theater/StageBar.svelte'), 'utf8');
	expect(source).toContain('inset-inline-start: calc(50% + var(--shift, 0px));');
	expect(source).toContain('--shift: calc(var(--aside) / 2);');
	expect(source).toContain('--shift: calc(var(--aside) / -2);');
	expect(source).toContain('max-inline-size: calc(100% - var(--space-8) - var(--aside));');
});

it('keeps no room and stays centred when nothing stands beside it', () => {
	draw({});
	const bar = host.querySelector('.stage-bar') as HTMLElement;
	expect(bar.style.getPropertyValue('--aside')).toBe('0px');
	expect(bar.className).not.toMatch(/aside-/);
});

it('says it is no width once it is shut', () => {
	const props = reactiveProps({
		open: false,
		label: 'Wall controls',
		children: words('controls'),
		wide: 50
	});
	mounted = mount(StageBar, { target: host, props }) as Record<string, unknown>;
	flushSync();
	expect(props.wide).toBe(0);
});
