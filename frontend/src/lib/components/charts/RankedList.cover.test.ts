/* The top few of something: led by the first, numbered under it, each bar its share of the top. */
import { afterEach, describe, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount, type ComponentProps } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import RankedList from './RankedList.svelte';

interface Row {
	value: number;
	said: string;
	of: string;
}

const row = (of: string, value: number): Row => ({ of, value, said: `${value} views` });
const ROWS = [row('noon', 8), row('dusk', 4), row('rain', 2)];

const name = createRawSnippet<[Row]>((given) => ({
	render: () => `<a href="/tags/${given().of}">${given().of}</a>`
}));
const cover = createRawSnippet<[Row]>((given) => ({
	render: () => `<img alt="" src="/cover/${given().of}" />`
}));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

function draw(over: Partial<ComponentProps<typeof RankedList<Row>>> = {}) {
	drawn = mount(RankedList<Row>, {
		target: document.body,
		props: { rows: ROWS, name, ...over }
	}) as Record<string, unknown>;
	flushSync();
}

const first = () => document.querySelector('.first');
const list = () => document.querySelector('ol')!;
const rows = () => [...list().querySelectorAll('li')];
const bars = () => rows().map((one) => one.querySelector<HTMLElement>('.share')!.style.inlineSize);

describe('a list led by its first', () => {
	it('draws the first apart with its picture, and numbers the rest from two', () => {
		draw({ lead: true, cover });

		expect(words(first())).toBe('1 noon 8 views');
		expect(first()?.querySelector('.lead-cover img')?.getAttribute('src')).toBe('/cover/noon');
		expect(list().getAttribute('start')).toBe('2');
		expect(rows().map(words)).toEqual(['2 dusk 4 views', '3 rain 2 views']);
		expect(rows()[0].querySelector('.cover img')?.getAttribute('src')).toBe('/cover/dusk');
	});

	it('measures the rest against the one that leads', () => {
		draw({ lead: true });

		expect(bars()).toEqual(['50%', '25%']);
		expect(document.querySelector('img')).toBeNull();
	});

	it('counts the first among the few it draws', () => {
		draw({ lead: true, most: 2 });

		expect(words(first())).toContain('noon');
		expect(rows().map(words)).toEqual(['2 dusk 4 views']);
	});

	it('draws no head where there is nothing to lead with', () => {
		draw({ lead: true, rows: [] });

		expect(first()).toBeNull();
		expect(rows()).toHaveLength(0);
	});
});

describe('a list on its own', () => {
	it('draws every row alike under its title, the first five of them', () => {
		draw({ title: 'Most viewed', rows: [6, 5, 4, 3, 2, 1].map((n) => row(`tag-${n}`, n)) });

		expect(words(document.querySelector('.ranked-list')).startsWith('Most viewed')).toBe(true);
		expect(first()).toBeNull();
		expect(list().getAttribute('start')).toBe('1');
		expect(rows()).toHaveLength(5);
		expect(words(rows()[0])).toBe('tag-6 6 views');
	});

	it('draws no bar at all where nothing was counted', () => {
		draw({ rows: [row('noon', 0), row('dusk', 0)] });

		expect(bars()).toEqual(['0%', '0%']);
	});
});
