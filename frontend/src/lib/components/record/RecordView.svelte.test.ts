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

import RecordView from './RecordView.svelte';

function field(over: Partial<FieldDescription> = {}): FieldDescription {
	return {
		key: 'details',
		subject: 'person',
		label: 'Details',
		kind: 'paragraph',
		shown: 'more',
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

function draw(values: Record<string, unknown>, showing?: 'more' | 'all'): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(RecordView, {
		target: host,
		props: { subject: 'person', values, label: 'About Jane', ...(showing ? { showing } : {}) }
	}) as Record<string, unknown>;
	flushSync();
	return host;
}

it('draws only what the server put behind the switch', () => {
	mocks.all = [
		field({ key: 'aliases', label: 'Aliases', kind: 'names', shown: 'record' }),
		field({ key: 'details', label: 'Details', shown: 'more' })
	];

	draw({ aliases: ['Janet'], details: 'a note' });

	const labels = [...host.querySelectorAll('dt')].map((one) => one.textContent);
	expect(labels).toEqual(['Details']);
	expect(host.textContent).not.toContain('Janet');
});

it('draws every field when there is no summary above it', () => {
	mocks.all = [
		field({ key: 'aliases', label: 'Aliases', kind: 'names', shown: 'record' }),
		field({ key: 'details', label: 'Details', shown: 'more' })
	];

	draw({ aliases: ['Janet'], details: 'a note' }, 'all');

	expect([...host.querySelectorAll('dt')].map((one) => one.textContent)).toEqual([
		'Aliases',
		'Details'
	]);
});

it('keeps a row for a field nobody has filled in', () => {
	mocks.all = [field()];

	draw({});

	expect(host.querySelector('dt')?.textContent).toBe('Details');
	expect(host.querySelector('dd')?.textContent?.trim()).toBe('—');
});

it('names the record for anybody who cannot see whose it is', () => {
	mocks.all = [field()];

	draw({ details: 'a note' });

	expect(host.querySelector('dl')?.getAttribute('aria-label')).toBe('About Jane');
});

it('draws nothing at all rather than an empty panel', () => {
	mocks.all = [field({ shown: 'record' })];

	draw({ details: 'a note' });

	expect(host.querySelector('dl')).toBeNull();
	expect(host.textContent?.trim()).toBe('');
});

it('keeps the registry order rather than sorting the rows', () => {
	mocks.all = [field({ key: 'zeta', label: 'Zeta' }), field({ key: 'alpha', label: 'Alpha' })];

	draw({ zeta: 'z', alpha: 'a' });

	expect([...host.querySelectorAll('dt')].map((one) => one.textContent)).toEqual(['Zeta', 'Alpha']);
});
