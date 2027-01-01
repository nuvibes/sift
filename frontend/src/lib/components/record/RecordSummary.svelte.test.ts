import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { FieldDescription } from '$lib/entity/records.svelte';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	all: [] as FieldDescription[]
}));

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	class Standing extends real.Fields {
		override of(): FieldDescription[] {
			return mocks.all;
		}
	}
	return { ...real, fields: new Standing() };
});

const copied = vi.hoisted(() => ({ text: [] as string[] }));
vi.mock('$lib/shell/clipboard', () => ({
	copyText: (text: string) => {
		copied.text.push(text);
		return Promise.resolve(true);
	}
}));

import RecordSummary from './RecordSummary.svelte';

function field(over: Partial<FieldDescription> = {}): FieldDescription {
	return {
		key: 'aliases',
		subject: 'person',
		label: 'Aliases',
		kind: 'names',
		shown: 'record',
		group: 'record',
		editable: true,
		links_to: null,
		help: null,
		imported: false,
		suggests: null,
		entry: null,
		ordered: false,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

beforeEach(() => {
	mocks.all = [];
});

function draw(values: Record<string, unknown>): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(RecordSummary, {
		target: host,
		props: { subject: 'person', values, label: 'Jane at a glance' }
	}) as Record<string, unknown>;
	flushSync();
	return host;
}

it('draws only what the server marked as belonging on the record', () => {
	mocks.all = [
		field(),
		field({ key: 'details', label: 'Details', kind: 'paragraph', shown: 'more' })
	];

	draw({ aliases: ['Janet'], details: 'a note' });

	expect(host.textContent).toContain('Janet');
	expect(host.textContent).not.toContain('a note');
});

it('names the row of other names without printing a word over it', () => {
	mocks.all = [field()];

	draw({ aliases: ['Janet', 'Jan'] });

	const row = host.querySelector('ul') as HTMLElement;
	expect(row.getAttribute('aria-label')).toBe('Aliases');
	expect(host.querySelectorAll('li')).toHaveLength(2);
	expect(host.textContent).not.toContain('Aliases');
});

it('reads an alias out of the shape a page happens to hold it in', () => {
	mocks.all = [field()];

	draw({ aliases: [{ alias: 'Janet' }, 'Jan'] });

	expect((host.textContent ?? '').replace(/\s+/g, ' ')).toContain('Janet Jan');
});

it('copies an other name when its chip is pressed', async () => {
	mocks.all = [field()];
	copied.text = [];

	draw({ aliases: ['Janet', 'Jan'] });
	const chips = host.querySelectorAll<HTMLButtonElement>('li.alias button');
	expect(chips).toHaveLength(2);
	chips[1].click();
	await vi.waitFor(() => expect(copied.text).toEqual(['Jan']));
});

it('draws nothing for a list nobody has filled in', () => {
	mocks.all = [field()];

	draw({ aliases: [] });

	expect(host.querySelector('ul')).toBeNull();
});

it('draws nothing at all when the record has no facts on it', () => {
	mocks.all = [field({ shown: 'more' })];

	draw({ aliases: ['Janet'] });

	expect(host.querySelector('.summary')).toBeNull();
});

it('opens a link in a new page without handing over where it came from', () => {
	mocks.all = [field({ key: 'links', label: 'Links', kind: 'links' })];

	draw({ links: [{ url: 'https://example.test/jane', site_name: null }] });

	const link = host.querySelector('a') as HTMLAnchorElement;
	expect(link.getAttribute('target')).toBe('_blank');
	expect(link.getAttribute('rel')).toContain('noopener');
	expect(link.getAttribute('rel')).toContain('noreferrer');
});

it('gives a wordless link a name to be read out', () => {
	mocks.all = [field({ key: 'links', label: 'Links', kind: 'links' })];

	draw({
		links: [
			{ url: 'https://www.example.test/jane?utm=1', site_name: null },
			{ url: 'https://other.test/jane', site_name: 'Other' }
		]
	});

	const links = [...host.querySelectorAll('a')].map((one) => one.getAttribute('aria-label'));
	expect(links).toEqual(['example.test', 'Other']);
});

it("draws each link with the pack's mark for its host, the glyph where the pack has none", () => {
	mocks.all = [field({ key: 'links', label: 'Links', kind: 'links' })];

	draw({
		links: [
			{ url: 'https://other.test/jane', site_name: 'Other' },
			{ url: 'https://third.test/jane', site_name: null }
		]
	});

	const first = (): HTMLImageElement | null => host.querySelectorAll('li')[0].querySelector('img');
	const second = (): HTMLImageElement | null => host.querySelectorAll('li')[1].querySelector('img');
	expect(first()?.getAttribute('src')).toBe('/api/sites/icons/for?host=other.test');
	expect(second()?.getAttribute('src')).toBe('/api/sites/icons/for?host=third.test');

	first()?.dispatchEvent(new Event('error'));
	second()?.dispatchEvent(new Event('error'));
	flushSync();
	expect(first()).toBeNull();
	expect(host.querySelectorAll('li')[0].querySelector('.icon')).not.toBeNull();
	expect(second()).toBeNull();
	expect(host.querySelectorAll('li')[1].querySelector('.icon')).not.toBeNull();
	expect(host.querySelectorAll('a')).toHaveLength(2);
});

it('leaves a fact that needs its label to the facts beside the name', () => {
	mocks.all = [field({ key: 'born', label: 'Born', kind: 'date' })];

	draw({ born: '2021-01-01T12:00:00Z' });

	expect(host.textContent).not.toContain('Born');
	expect(host.textContent).not.toContain('2021');
});
