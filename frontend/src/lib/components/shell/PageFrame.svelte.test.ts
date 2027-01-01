import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, describe, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { createRawSnippet } from 'svelte';

import PageFrame from './PageFrame.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { pageScroll } from './page-scroll';
import { pageTrail } from './trail.svelte';

const HERE = dirname(fileURLToPath(import.meta.url));

const body = createRawSnippet(() => ({ render: () => '<p>a screen</p>' }));

let host: HTMLElement | null = null;
let frame: Record<string, unknown> | null = null;

afterEach(() => {
	if (frame) unmount(frame);
	frame = null;
	host?.remove();
	host = null;
});

function draw(props: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.appendChild(host);
	frame = mount(PageFrame, { target: host, props: { children: body, ...props } });
	flushSync();
	return host.querySelector('.frame-body') as HTMLElement;
}

describe('a frame and the position memory', () => {
	it('says which box a screen scrolls in', () => {
		const scroller = draw();
		expect(scroller).not.toBeNull();
		Object.defineProperty(scroller, 'scrollTop', { value: 406, configurable: true });

		expect(pageScroll.capture()).toBe(406);
	});

	it('stops saying so when the screen goes', () => {
		const scroller = draw();
		Object.defineProperty(scroller, 'scrollTop', { value: 406, configurable: true });

		unmount(frame!);
		frame = null;

		expect(pageScroll.capture()).toBe(0);
	});
});

describe('the trail band', () => {
	const trail = [{ label: 'People', href: '/people' }, { label: 'Somebody' }];

	afterEach(() => {
		phoneWidth.yes = false;
	});

	it('says the trail to the top bar on a desk, and draws no band above the header', () => {
		draw({ crumbs: trail });

		expect(host!.querySelector('.frame-trail')).toBeNull();
		expect(host!.querySelector('nav[aria-label="Breadcrumb"]')).toBeNull();
		expect(host!.querySelector('.frame')?.classList.contains('trailed')).toBe(false);
		expect(pageTrail.crumbs.map((crumb) => crumb.label)).toEqual(['People', 'Somebody']);
	});

	it('takes the trail back when the screen goes, and only its own', () => {
		draw({ crumbs: trail });
		unmount(frame!);
		frame = null;
		expect(pageTrail.crumbs).toEqual([]);

		const newer = Symbol('newer');
		pageTrail.say(newer, [{ label: 'Tags', href: '/tags' }, { label: 'A tag' }]);
		draw({ crumbs: trail });
		pageTrail.say(newer, [{ label: 'Tags', href: '/tags' }, { label: 'A tag' }]);
		unmount(frame!);
		frame = null;
		expect(pageTrail.crumbs.map((crumb) => crumb.label)).toEqual(['Tags', 'A tag']);
		pageTrail.unsay(newer);
	});

	it('draws the trail as the first line of the page on a phone, above the header', () => {
		phoneWidth.yes = true;
		draw({ crumbs: trail });

		const band = host!.querySelector('.frame-trail');
		expect(band).not.toBeNull();
		expect(band!.querySelector('nav[aria-label="Breadcrumb"]')?.textContent).toContain('People');
		expect(host!.querySelector('.frame')?.classList.contains('trailed')).toBe(true);
		expect(pageTrail.crumbs).toEqual([]);
	});

	it('shows one crumb nowhere', () => {
		draw({ crumbs: [{ label: 'People' }] });
		expect(host!.querySelector('.frame-trail')).toBeNull();
		expect(pageTrail.crumbs).toEqual([]);

		unmount(frame!);
		frame = null;
		host?.remove();
		phoneWidth.yes = true;
		draw({ crumbs: [{ label: 'People' }] });
		expect(host!.querySelector('.frame-trail')).toBeNull();
	});
});

describe("every screen's first line", () => {
	const stylesheet = readFileSync(resolve(HERE, 'PageFrame.svelte'), 'utf8');
	const pageHeader = readFileSync(resolve(HERE, 'PageHeader.svelte'), 'utf8');
	const appCss = readFileSync(resolve(HERE, '../../../app.css'), 'utf8');

	it('is the inset of the page under the top bar on a desk, with a trail or without', () => {
		const header = stylesheet.match(/\n\t\.frame-header \{\n\t\tpadding-block-start: ([^;]*);/);
		expect(header, 'no desk rule for the header inset in PageFrame').not.toBeNull();
		expect(header![1]).toBe('var(--page-pad)');
		const desk = stylesheet.slice(
			0,
			stylesheet.indexOf(
				'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {\n\t\t.frame-header'
			)
		);
		expect(desk).not.toMatch(/\.frame\.trailed \.frame-header/);
	});

	it('is the line the title of Theater stands on', () => {
		const inset = pageHeader.match(/\.page-header\.inset \{\n\t\tpadding: (\S+)/);
		const pad = appCss.match(/\n\t--page-pad: ([^;]*);/);
		expect(inset).not.toBeNull();
		expect(pad).not.toBeNull();
		expect(inset![1]).toBe(pad![1]);
	});
});

describe('the picture a screen stands on', () => {
	const stylesheet = readFileSync(resolve(HERE, 'PageFrame.svelte'), 'utf8');

	it('spans the whole page, foot included, not the rows above the body alone', () => {
		const layer = stylesheet.match(/\n\t\.frame-backdrop\s*\{([^}]*)\}/);
		expect(layer, 'no .frame-backdrop block in PageFrame').not.toBeNull();

		expect(layer![1]).toContain('grid-row: 1 / -1;');
	});

	it('runs edge to edge rather than being inset like the furniture standing on it', () => {
		const layer = stylesheet.match(/\n\t\.frame-backdrop\s*\{([^}]*)\}/);
		expect(layer, 'no .frame-backdrop block in PageFrame').not.toBeNull();

		expect(layer![1], "the ground is the page's width, so it takes no margin").not.toMatch(
			/margin/
		);
		expect(layer![1], 'a ground with a corner is a card').not.toMatch(/radius/);
	});

	it('sizes the picture to the layer rather than letting it keep its own width', () => {
		const picture = stylesheet.match(/\n\t\.backdrop-picture\s*\{([^}]*)\}/);
		expect(picture, 'no .backdrop-picture block in PageFrame').not.toBeNull();

		for (const axis of ['inline-size', 'block-size'])
			expect(picture![1]).toContain(`${axis}: calc(100% + 4 * var(--band-blur));`);
		expect(picture![1]).toContain('inset: calc(-2 * var(--band-blur));');

		expect(picture![1]).toContain('object-fit: cover;');
		expect(picture![1]).toContain('object-position: center;');
	});
});

describe("the trail band's height", () => {
	const stylesheet = readFileSync(resolve(HERE, 'PageFrame.svelte'), 'utf8');

	it('is a floor, so a trail that wraps onto a second line pushes the title down instead of being cut', () => {
		const band = stylesheet.match(/\n\t\.frame-trail\s*\{([^}]*)\}/);
		expect(band, 'no .frame-trail block in PageFrame').not.toBeNull();
		expect(band![1]).toContain('min-block-size: calc(var(--page-pad) + var(--space-3));');
		expect(band![1]).not.toMatch(/(^|[^-])block-size:/);
	});
});

describe('at a phone width the rows above the body scroll with it', () => {
	const header = createRawSnippet(() => ({ render: () => '<h1>A title</h1>' }));
	const tools = createRawSnippet(() => ({ render: () => '<nav>Tabs</nav>' }));
	const crumbs = [{ label: 'People', href: '/people' }, { label: 'Somebody' }];

	afterEach(() => {
		phoneWidth.yes = false;
	});

	it('draws them inside the scrolling box on a phone', () => {
		phoneWidth.yes = true;
		const scroller = draw({ header, tools, crumbs });
		for (const row of ['.frame-trail', '.frame-header', '.frame-tools'])
			expect(scroller.querySelector(row), `${row} is not in the scrolling box`).not.toBeNull();
		expect(host!.querySelectorAll('.frame-header')).toHaveLength(1);
	});

	it('keeps them in their own tracks on a desktop', () => {
		const scroller = draw({ header, tools, crumbs });
		expect(scroller.querySelector('.frame-header')).toBeNull();
		expect(host!.querySelector('.frame > .frame-header')).not.toBeNull();
		expect(host!.querySelector('.frame > .frame-tools')).not.toBeNull();
	});

	it('keeps them in their own tracks over a body that fills its box, on a phone too', () => {
		phoneWidth.yes = true;
		const scroller = draw({ header, tools, crumbs, fillBody: true });
		expect(scroller.querySelector('.frame-header')).toBeNull();
		expect(host!.querySelector('.frame > .frame-header')).not.toBeNull();
	});
});
