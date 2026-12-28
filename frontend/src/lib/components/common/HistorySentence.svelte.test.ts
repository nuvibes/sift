/* One History line's links, followed.
 *
 * A line naming a setting ("You changed Log detail") links to its row. Followed as an ordinary
 * navigation from a settings address that was opened directly, it would change only the route's
 * parameters, the panel would fade out and the screen would stand empty. So it opens the panel the way every
 * settings link does, and every other link stays the browser's.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import HistorySentence from './HistorySentence.svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import type { HistoryLink, HistoryPiece } from './history';

const opened = vi.hoisted(() => vi.fn((event: MouseEvent) => event.preventDefault()));
vi.mock('$lib/settings-ui/settings-view', () => ({ openSettingsInstead: opened }));

let host: HTMLElement;
let drawn: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
	opened.mockClear();
});

function words(text: string): HistoryPiece {
	return { text, kind: null, id: null, href: null, gone: false, rest: [], lead: '' };
}

function thing(kind: string, id: string, text: string, href: string): HistoryPiece {
	return { text, kind, id, href, gone: false, rest: [], lead: '' };
}

function draw(pieces: HistoryPiece[]): HTMLAnchorElement {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(HistorySentence, { target: host, props: { pieces } });
	flushSync();
	return host.querySelector('a.named') as HTMLAnchorElement;
}

describe('a link in a History line', () => {
	it('opens a setting through the settings panel, at its section and row', () => {
		const link = draw([
			words('You changed '),
			thing('setting', 'logs.detail', 'Log detail', '/settings/logs#logs.detail')
		]);

		link.click();

		expect(opened).toHaveBeenCalledTimes(1);
		expect(opened.mock.calls[0].slice(1)).toEqual(['logs', 'logs.detail', undefined]);
	});

	it('leaves any other link to the browser', () => {
		const link = draw([words('Tagged '), thing('person', 'p-1', 'Wren Halloway', '/people/p-1')]);
		const stay = (event: Event) => event.preventDefault();
		document.addEventListener('click', stay);

		link.click();
		document.removeEventListener('click', stay);

		expect(opened).not.toHaveBeenCalled();
	});
});

describe('a person under "Show each"', () => {
	function drawPeople(entries: HistoryLink[]) {
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(HistorySentence, {
			target: host,
			props: {
				pieces: [words('Sift named 2 people')],
				detail: [{ kind: 'person', words: '2 people', entries }]
			}
		});
		flushSync();
	}

	const person = (over: Partial<HistoryLink>): HistoryLink => ({
		kind: 'person',
		id: 'p-1',
		name: 'Wren Halloway',
		href: null,
		gone: false,
		...over
	});
	const pictures = () => [...host.querySelectorAll('li img')].map((one) => one.getAttribute('src'));

	it('asks for no picture where the link says there is none, and shows the letter', () => {
		drawPeople([person({ pictured: false, art: 'v1' })]);
		expect(pictures()).toEqual([]);
		expect(host.querySelector('li')?.textContent).toContain('Wren Halloway');
	});

	it('asks for the cover the link names, by its token, where it has one', () => {
		drawPeople([person({ pictured: true, art: 'v1', cover_asset_id: 'a-9' })]);
		expect(pictures()).toEqual(['/api/people/p-1/cover?v=v1.a-9']);
	});

	it('asks for nothing for a person who has since been deleted', () => {
		drawPeople([person({ id: 'p-gone', name: 'Esme (since deleted)', gone: true })]);
		expect(pictures()).toEqual([]);
		expect(host.querySelector('li a')).toBeNull();
	});
});

describe("a run's failures", () => {
	it('open under "Show which", each reason over the files it stopped, each file a way to it', () => {
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(HistorySentence, {
			target: host,
			props: {
				pieces: [words('Sift ran Generate in 2 min: 8 files, 3 failed')],
				detail: [
					{
						kind: 'failed',
						words: "2 files: A file couldn't be read.",
						entries: ['a1', 'a2'].map((id) => ({
							kind: 'asset',
							id,
							name: `${id}.mp4`,
							href: null,
							gone: false
						}))
					},
					{ kind: 'failed', words: 'The disk ran out of room.', entries: [] }
				]
			}
		});
		flushSync();
		expect(host.querySelector('summary')?.textContent).toBe('Show which');
		const headings = [...host.querySelectorAll('.heading')].map((one) => one.textContent?.trim());
		expect(headings.map((one) => one?.split(/\s{2,}|\n/).at(-1))).toEqual([
			expect.stringContaining("2 files: A file couldn't be read."),
			expect.stringContaining('The disk ran out of room.')
		]);
		expect([...host.querySelectorAll('li a')].map((one) => one.getAttribute('href'))).toEqual([
			'/asset/a1',
			'/asset/a2'
		]);
		expect(host.querySelectorAll('ul')).toHaveLength(1);
	});
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 6; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
}

describe('a press on many files under "Show each"', () => {
	function link(id: string): HistoryLink {
		return { kind: 'asset', id, name: `${id}.jpg`, href: null, gone: false };
	}

	function drawPress(
		total: number,
		first: number,
		more: (offset: number) => Promise<HistoryLink[]>
	) {
		host = document.createElement('div');
		document.body.append(host);
		const entries = Array.from({ length: first }, (_, at) => link(`f${at}`));
		drawn = mount(HistorySentence, {
			target: host,
			props: {
				pieces: [words(`You tagged ${total} files with Dusk`)],
				detail: [{ kind: 'asset', words: `${first} of ${total} files`, entries }],
				files: { of: 'e1', total, more }
			}
		});
		flushSync();
	}

	const button = () =>
		[...host.querySelectorAll('button')].find((one) => one.textContent?.trim().startsWith('Show '));
	const rows = () => host.querySelectorAll('ul[aria-label] li');

	it('stays shut with the count on the line, and lists a first few as files to open', () => {
		drawPress(250, 100, vi.fn());
		const each = host.querySelector('details') as HTMLDetailsElement;
		expect(each.open).toBe(false);
		expect(host.textContent).toContain('You tagged 250 files with Dusk');
		expect(rows()).toHaveLength(5);
		expect(host.textContent).toContain('5 of 250');
		expect(host.querySelector('ul')?.getAttribute('aria-label')).toBe('100 of 250 files');
		expect(host.querySelector('a.asset-link')?.getAttribute('href')).toBe('/asset/f0');
	});

	it('steps on from five, reading the next page where a step reaches past what it holds', async () => {
		const more = vi.fn(async (offset: number) =>
			Array.from({ length: Math.min(100, 12 - offset) }, (_, at) => link(`f${offset + at}`))
		);
		drawPress(12, 5, more);
		expect(button()?.textContent?.trim()).toBe('Show 5 more');

		button()?.click();
		await vi.waitFor(() => expect(rows()).toHaveLength(10));
		expect(more).toHaveBeenCalledTimes(1);
		expect(more).toHaveBeenLastCalledWith(5);
		expect(button()?.textContent?.trim()).toBe('Show 2 more');

		button()?.click();
		flushSync();
		expect(rows()).toHaveLength(12);
		expect(more, 'the last two were read with the page').toHaveBeenCalledTimes(1);
		expect(button()?.textContent?.trim()).toBe('Show fewer');
	});

	it('keeps the files of every page it has read, in order', async () => {
		const more = vi.fn(async (offset: number) =>
			Array.from({ length: Math.min(5, 18 - offset) }, (_, at) => link(`f${offset + at}`))
		);
		drawPress(18, 5, more);

		for (const held of [10, 18]) {
			button()?.click();
			await settle();
			expect(rows()).toHaveLength(held);
		}

		expect(more.mock.calls).toEqual([[5], [10], [15]]);
		expect([...rows()].map((one) => one.textContent?.trim())).toEqual(
			Array.from({ length: 18 }, (_, at) => `f${at}.jpg`)
		);
	});
});

describe('a row drawn again for another press', () => {
	const link = (id: string): HistoryLink => ({
		kind: 'asset',
		id,
		name: `${id}.jpg`,
		href: null,
		gone: false
	});
	const press = (of: string, more: () => Promise<HistoryLink[]>) => ({
		pieces: [words(`Tagged 9 files (${of})`)],
		detail: [
			{ kind: 'asset', words: '9 files', entries: Array.from({ length: 5 }, () => link(of)) }
		],
		files: { of, total: 9, more }
	});

	/** The four files past the five a line holds. */
	const rest = (name: string) => [name, 'two', 'three', 'four'].map(link);

	function open(first: ReturnType<typeof press>) {
		const props = reactiveProps(first);
		host = document.createElement('div');
		document.body.append(host);
		drawn = mount(HistorySentence, { target: host, props });
		flushSync();
		return props;
	}
	const showMore = async () => {
		[...host.querySelectorAll('button')]
			.find((one) => one.textContent?.trim().startsWith('Show '))!
			.click();
		await settle();
	};

	it('draws none of the files read for the last one', async () => {
		const props = open(press('e1', async () => rest('late')));
		await showMore();
		expect(host.textContent).toContain('late.jpg');
		Object.assign(
			props,
			press('e2', async () => rest('own'))
		);
		await settle();
		expect(host.textContent).toContain('e2.jpg');
		await showMore();
		expect(host.textContent).toContain('own.jpg');
		expect(host.textContent).not.toContain('late.jpg');
	});

	it('nor a page that lands before its own are asked for', async () => {
		let land: (page: HistoryLink[]) => void = () => {};
		const props = open(press('e1', () => new Promise((done: typeof land) => (land = done))));
		await showMore();
		Object.assign(
			props,
			press('e2', async () => rest('own'))
		);
		await settle();
		land(rest('late'));
		await settle();
		await showMore();
		expect(host.textContent).toContain('own.jpg');
		expect(host.textContent).not.toContain('late.jpg');
	});

	it('nor a page that lands since, which does not hold up its own', async () => {
		let land: (page: HistoryLink[]) => void = () => {};
		const props = open(press('e1', () => new Promise((done: typeof land) => (land = done))));
		await showMore();
		Object.assign(
			props,
			press('e2', async () => rest('own'))
		);
		await settle();
		await showMore();
		land(rest('late'));
		await settle();
		expect(host.textContent).toContain('own.jpg');
		expect(host.textContent).not.toContain('late.jpg');
	});
});
