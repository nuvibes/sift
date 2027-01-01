import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import RecordValue from './RecordValue.svelte';
import type { FieldKind, RecordLink } from '$lib/entity/records.svelte';
import { appearance } from '$lib/theme/appearance.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

function draw(kind: FieldKind, value: unknown): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(RecordValue, { target: host, props: { kind, value } }) as Record<string, unknown>;
	flushSync();
	return host;
}

function text(kind: FieldKind, value: unknown): string {
	return (draw(kind, value).textContent ?? '').trim();
}

const DASH = '—';

it.each([
	['nothing at all', null],
	['a field never sent', undefined],
	['a box somebody emptied', ''],
	['a list with nothing in it', []]
])('draws a dash for %s', (_what, value) => {
	expect(text('text', value)).toBe(DASH);
	expect(host.querySelector('.unset')).not.toBeNull();
});

it.each([
	[true, 'Yes'],
	[1, 'Yes'],
	['1', 'Yes'],
	[false, 'No'],
	[0, 'No'],
	['0', 'No']
])('draws a flag %s as a word', (value, said) => {
	expect(text('flag', value)).toBe(said);
	expect(host.querySelector('.unset')).toBeNull();
});

it('does not call zero empty', () => {
	expect(text('count', 0)).toBe('0');
	expect(host.querySelector('.unset')).toBeNull();
});

it.each([
	[0, '0 B'],
	[999, '999 B'],
	[1000, '1.0 kB'],
	[1500, '1.5 kB'],
	[9999, '10.0 kB'],
	[10_000, '10 kB'],
	[1_000_000, '1.0 MB'],
	[1_500_000_000, '1.5 GB'],
	[2_000_000_000_000, '2.0 TB'],
	[5_000_000_000_000_000, '5000 TB']
])('draws %i bytes as %s', (count, expected) => {
	expect(text('bytes', count)).toBe(expected);
});

it('draws a length of zero as a blank rather than as 0:00', () => {
	expect(text('duration', 0)).toBe('\u2014');
});

it.each([
	[1000, '0:01'],
	[59_000, '0:59'],
	[60_000, '1:00'],
	[95_000, '1:35'],
	[3_599_000, '59:59'],
	[3_600_000, '1:00:00'],
	[3_661_000, '1:01:01']
])('draws %i milliseconds as %s', (ms, expected) => {
	expect(text('duration', ms)).toBe(expected);
});

it('reads a timestamp as whole seconds and a date as text', () => {
	const noon = Date.UTC(2021, 0, 1, 12, 0, 0) / 1000;
	const asTimestamp = text('timestamp', noon);
	const asDate = text('date', '2021-01-01T12:00:00Z');

	expect(asTimestamp).toContain('2021');
	expect(asTimestamp).not.toContain('1970');
	expect(asDate).toContain('2021');
});

it('draws a plain day as that day, whatever the zone is', () => {
	const drawn = text('date', '1991-07-09');
	const local = new Date(1991, 6, 9).toLocaleDateString(undefined, {
		year: 'numeric',
		month: 'short',
		day: 'numeric'
	});

	expect(drawn).toBe(local);
	expect(drawn).toContain('9');
});

it('rounds a rate to two places and says what it is', () => {
	expect(text('rate', 29.970029)).toBe('29.97 fps');
	expect(text('rate', 60)).toBe('60 fps');
});

it('draws dimensions as width by height', () => {
	expect(text('dimensions', [1920, 1080])).toBe('1920 x 1080');
});

it('draws a count as itself', () => {
	expect(text('count', 42)).toBe('42');
});

it('falls back to the plain value when a number field holds text', () => {
	expect(text('bytes', 'a lot')).toBe('a lot');
	expect(text('duration', 'ages')).toBe('ages');
	expect(text('rate', 'fast')).toBe('fast');
});

it('draws a list of names as a real list of chips', () => {
	draw('names', ['Jane', 'Janet']);

	const row = host.querySelector('ul');
	expect(row).not.toBeNull();
	expect(host.querySelectorAll('li')).toHaveLength(2);
	expect((row?.textContent ?? '').replace(/\s+/g, ' ').trim()).toBe('Jane Janet');
});

it('links a tag to its own page', () => {
	draw('tags', [{ id: 't1', name: 'runway' }]);

	const link = host.querySelector('a') as HTMLAnchorElement;
	expect(link.getAttribute('href')).toBe('/tags/t1');
	expect(link.textContent?.trim()).toBe('runway');
});

it('opens a link in a new page without handing over where it came from', () => {
	draw('links', [{ id: 'l1', url: 'https://example.test/a?utm=1', site_name: 'Example' }]);

	const link = host.querySelector('a') as HTMLAnchorElement;
	expect(link.getAttribute('href')).toBe('https://example.test/a?utm=1');
	expect(link.getAttribute('target')).toBe('_blank');
	expect(link.getAttribute('rel')).toContain('noopener');
	expect(link.getAttribute('rel')).toContain('noreferrer');
	expect(link.textContent?.trim()).toBe('Example');
});

it('names a link by its address when the site is not known', () => {
	draw('links', [{ id: 'l1', url: 'https://example.test/a', site_name: null }]);

	expect(host.querySelector('a')?.textContent?.trim()).toBe('example.test/a');
});

it("draws the site's own mark before each link, asked by the host alone", () => {
	draw('links', [
		{ id: 'l1', url: 'https://en.example.test/wiki/Page?q=1', site_name: null },
		'https://quillhouse.example/wren'
	]);

	const marks = [...host.querySelectorAll('a')].map((one) => one.querySelector('img.mark'));
	expect(marks.map((one) => one?.getAttribute('src'))).toEqual([
		'/api/sites/icons/for?host=en.example.test',
		'/api/sites/icons/for?host=quillhouse.example'
	]);
	expect(marks[0]?.getAttribute('alt')).toBe('');
	expect(host.querySelector('a')?.textContent?.trim()).toBe('en.example.test/wiki/Page?q=1');
});

it('takes the mark away when the pack has none for that host, and keeps the words', () => {
	draw('links', [{ id: 'l1', url: 'https://nobody.example/x', site_name: 'Nobody' }]);

	const mark = host.querySelector('img.mark') as HTMLImageElement;
	expect(mark).not.toBeNull();
	mark.dispatchEvent(new Event('error'));
	flushSync();

	expect(host.querySelector('img.mark')).toBeNull();
	expect(host.querySelector('a')?.textContent?.trim()).toBe('Nobody');
});

it('draws no mark for an address with no host to ask about', () => {
	draw('links', ['not an address', 'https://localhost/x']);

	expect(host.querySelectorAll('a')).toHaveLength(2);
	expect(host.querySelector('img.mark')).toBeNull();
});

it('keeps the line breaks somebody typed', () => {
	draw('paragraph', 'one\ntwo');

	const written = host.querySelector('.paragraph') as HTMLElement;
	expect(written).not.toBeNull();
	expect(written.textContent).toBe('one\ntwo');
});

it('says a box constant in a word field as the word, the way the History line does', () => {
	expect(text('word', 'BLONDE')).toBe('Blonde');
	expect(text('word', 'mp4')).toBe('mp4');
});

it.each(['filename', 'path', 'word'] as FieldKind[])(
	'draws %s in the face that does not re-order it',
	(kind) => {
		draw(kind, 'clip.mp4');
		expect(host.querySelector('.exact')).not.toBeNull();
		expect(host.querySelector('.plain')).toBeNull();
	}
);

it('draws a single address as a link that opens away from the page', () => {
	const shown = draw('link', 'https://example.com/watch/1');
	const anchor = shown.querySelector('a');

	expect(anchor?.getAttribute('href')).toBe('https://example.com/watch/1');
	expect(anchor?.getAttribute('target')).toBe('_blank');
	expect(anchor?.getAttribute('rel')).toContain('noopener');
	expect(anchor?.getAttribute('rel')).toContain('noreferrer');
});

it('reads an address without its scheme, because that is not how anybody recognises a site', () => {
	expect(text('link', 'https://example.com/watch/1')).toBe('example.com/watch/1');
	expect(text('link', 'http://example.com/x')).toBe('example.com/x');
});

it('draws no link at all when there is no address, rather than an empty one', () => {
	expect(text('link', null)).toBe(DASH);
	expect(draw('link', null).querySelector('a')).toBeNull();
	expect(text('link', '')).toBe(DASH);
});

function drawLink(kind: FieldKind, value: unknown, link: RecordLink): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(RecordValue, { target: host, props: { kind, value, link } }) as Record<
		string,
		unknown
	>;
	flushSync();
	return host;
}

it('draws a value that names something as a chip that opens it', () => {
	const shown = drawLink('text', 'Northlight Group', {
		kind: 'site',
		id: 'pf1',
		href: '/sites/pf1'
	});
	const anchor = shown.querySelector('a');

	expect(anchor?.getAttribute('href')).toBe('/sites/pf1');
	expect(shown.querySelector('.label')?.textContent?.trim()).toBe('Northlight Group');
	expect(shown.querySelector('img')?.getAttribute('src')).toBe('/api/sites/pf1/cover');
	expect(anchor?.getAttribute('target')).toBeNull();
});

it('draws the same value as plain text when it leads nowhere', () => {
	expect(draw('text', 'Northlight Group').querySelector('a')).toBeNull();
	expect(text('text', 'Northlight Group')).toBe('Northlight Group');
});

it('draws a dash rather than an empty chip when the value is gone', () => {
	const shown = drawLink('text', '', { kind: 'site', id: 'pf1', href: '/sites/pf1' });
	expect((shown.textContent ?? '').trim()).toBe(DASH);
	expect(shown.querySelector('a')).toBeNull();
});

it('draws a height in whichever system this account reads in', () => {
	appearance.units = 'metric';
	expect(text('length', 175)).toBe('175 cm');

	appearance.units = 'imperial';
	expect(text('length', 175)).toBe('5 ft 9 in');

	appearance.units = 'metric';
});
