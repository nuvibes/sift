import { afterEach, describe, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type ComponentProps } from 'svelte';
import EntityGrid from './EntityGrid.svelte';
import gridSource from './EntityGrid.svelte?raw';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import { gridSize } from '$lib/grid/grid.svelte';
import { SIZE_STEPS } from '$lib/grid/justify';
import { navItem } from '$lib/components/shell/nav';
import type { IconName } from '$lib/design/icons';
import codepoints from '$lib/generated/icon-codepoints.json';
import people from '../../../routes/people/+page.svelte?raw';
import sites from '../../../routes/sites/+page.svelte?raw';
import collections from '../../../routes/collections/+page.svelte?raw';
import photoSets from '../../../routes/photo-sets/+page.svelte?raw';
import tags from '../../../routes/tags/+page.svelte?raw';

let host: HTMLElement;
let instance: Record<string, unknown> | null = null;

function words(text: string) {
	return createRawSnippet(() => ({ render: () => `<p>${text}</p>` }));
}

const EMPTY = 'No tags yet.';

type Props = ComponentProps<typeof EntityGrid>;

function draw(props: Partial<Props>) {
	host = document.createElement('div');
	document.body.append(host);
	const all: Props = {
		title: 'Tags',
		icon: 'shoppingmode',
		empty: EMPTY,
		drawn: 0,
		children: words('a card'),
		...props
	};
	instance = mount(EntityGrid, { target: host, props: all });
	flushSync();
}

afterEach(() => {
	if (instance) void unmount(instance, { outro: false });
	instance = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe("a phone's joined wall", () => {
	it('says the next cards could not be read, under the ones it has, and asks again', () => {
		let asked = 0;
		const joined = { joins: true, failed: 'after' as const, again: () => (asked += 1) };
		draw({ drawn: 1, joined, noun: 'tags', indexed: true });
		expect(host.querySelector('.wall')?.className).toMatch(/joined.*indexed/);
		expect(host.querySelector('.page-header.lettered')).not.toBeNull();
		expect(host.textContent).toContain('a card');
		expect(host.textContent).toContain("Sift couldn't load the next tags.");
		[...host.querySelectorAll('button')]
			.find((one) => one.textContent?.includes('Try again'))!
			.click();
		expect(asked).toBe(1);
	});
});

describe('what the wall draws', () => {
	it('draws the cards when it has rows, whatever any total says', () => {
		draw({ drawn: 1, total: 0 });

		expect(host.textContent).toContain('a card');
		expect(host.textContent).not.toContain(EMPTY);
	});

	it('draws the note when it has none', () => {
		draw({ drawn: 0 });

		expect(host.textContent).toContain(EMPTY);
		expect(host.textContent).not.toContain('a card');
	});

	it("draws each wall's own glyph over its empty note, the rail's for that entity", () => {
		const walls = { people, sites, collections, 'photo-sets': photoSets, tags };
		for (const [id, source] of Object.entries(walls)) {
			const icon = navItem(id)?.icon as IconName;
			expect(icon, id).toBeTruthy();
			expect(source, id).toContain(`icon="${icon}"`);

			draw({ drawn: 0, icon });
			const glyph = host.querySelector('.empty .glyph .icon')?.textContent;
			expect(glyph, id).toBe(String.fromCodePoint(parseInt(codepoints[icon], 16)));
			void unmount(instance!, { outro: false });
			instance = null;
			host.remove();
		}
	});

	it('says it is waiting rather than saying there is nothing', () => {
		draw({ drawn: 0, loading: true });

		expect(host.textContent).not.toContain(EMPTY);
		expect(host.querySelector('[aria-busy="true"]')).not.toBeNull();
	});

	it('waits under whole cards on the wall of the cards to come, past the foot of the window', () => {
		draw({ drawn: 0, loading: true, indexed: true });
		const wall = host.querySelector('.loading .wall');
		expect(wall?.classList.contains('indexed')).toBe(true);
		const cards = [...host.querySelectorAll('.loading .card')];
		expect(cards.length * 200).toBeGreaterThan(window.innerWidth * 2);
		expect(cards.every((card) => card.querySelector('.face') && card.querySelector('.marks'))).toBe(
			true
		);
	});

	it('says what went wrong rather than saying there is nothing', () => {
		draw({ drawn: 0, failed: 'The tags could not be loaded.' });

		expect(host.textContent).toContain('could not be loaded');
		expect(host.textContent).not.toContain(EMPTY);
	});

	it('puts the pager under the cards, so every wall keeps it in one place', () => {
		draw({ drawn: 1, pager: words('a pager') });

		expect(host.textContent).toContain('a pager');
	});
});

describe("the wall at a phone's width", () => {
	afterEach(() => {
		removeStyles();
		gridSize.step = null;
	});

	function columns(props: Partial<Props>): string {
		draw({ drawn: 1, ...props });
		const wall = host.querySelector('.wall') as HTMLElement;
		const media =
			'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';
		expect(gridSource, 'the wall has no phone rule').toContain(media);
		applyStyles(gridSource.replaceAll(media, '@media screen'), wall);
		return getComputedStyle(wall).gridTemplateColumns;
	}

	it('is two columns of cards', () => {
		expect(columns({})).toBe('repeat(2, minmax(0, 1fr))');
	});

	it('is two columns whatever size was chosen on a wide window', () => {
		gridSize.step = SIZE_STEPS[0];
		expect(columns({})).toBe('repeat(2, minmax(0, 1fr))');
	});

	it('is five on its side, where two would each stand taller than the screen', () => {
		draw({ drawn: 1 });
		const wall = host.querySelector('.wall') as HTMLElement;
		const media =
			'@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px)';
		expect(gridSource).toContain(media);
		applyStyles(gridSource.replace(media, '@media screen'), wall);
		expect(getComputedStyle(wall).gridTemplateColumns).toBe('repeat(5, minmax(0, 1fr))');
	});

	it('is one column of rows', () => {
		expect(columns({ rows: true })).toBe('minmax(0, 1fr)');
	});

	it('waits under rows where rows are coming', () => {
		draw({ drawn: 0, loading: true, rows: true });
		expect(host.querySelector('.loading .wall')?.classList.contains('rows')).toBe(true);
		expect(host.querySelector('.loading .line .round')).not.toBeNull();
	});
});

describe('what floats over the wall', () => {
	it("draws it inside the frame, where the frame's footer can be read", () => {
		draw({ drawn: 1, floating: words('a bar') });
		const bar = [...host.querySelectorAll('p')].find((one) => one.textContent === 'a bar');
		expect(bar, 'the floating snippet was not drawn').toBeDefined();
		expect(bar!.closest('.frame')).not.toBeNull();
	});

	const walls = import.meta.glob(
		'/src/routes/{people,sites,tags,collections,photo-sets}/+page.svelte',
		{
			query: '?raw',
			import: 'default',
			eager: true
		}
	) as Record<string, string>;

	it('is handed the selection bar by every wall of things, rather than drawn after it', () => {
		expect(Object.keys(walls)).toHaveLength(5);
		for (const [path, source] of Object.entries(walls)) {
			const inside = source.slice(
				source.indexOf('{#snippet floating()}'),
				source.indexOf('</EntityGrid>')
			);
			expect(source.includes('{#snippet floating()}'), `${path} hands no floating snippet`).toBe(
				true
			);
			expect(inside, `${path} draws its selection bar outside the frame`).toContain(
				'<EntitySelectionBar'
			);
		}
	});
});
