/* A face whose picture will not load, left as its initial everywhere it stands. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Race from './Race.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

it('is not asked for again on any podium, and the others keep theirs', () => {
	const row = (id: string) => ({
		piece: { text: id, kind: 'person', id, lead: '', rest: [] },
		cover: `/${id}.jpg`
	});
	const month = (label: string) => ({
		label,
		parts: [
			{ kind: 'marram', value: 5, said: '5 hours' },
			{ kind: 'dune', value: 2, said: '2 hours' }
		]
	});
	drawn = mount(Race, {
		target: document.body,
		props: {
			rows: [row('marram'), row('dune')] as never,
			chart: { unit: 'ms', bars: [month('Jan'), month('Feb')] } as never
		}
	}) as Record<string, unknown>;
	flushSync();
	const pictures = (id: string) => document.querySelectorAll(`img[src="/${id}.jpg"]`);
	expect([pictures('marram').length, pictures('dune').length]).toEqual([3, 3]);

	pictures('marram')[0].dispatchEvent(new Event('error'));
	flushSync();

	expect([pictures('marram').length, pictures('dune').length]).toEqual([0, 3]);
	expect(document.querySelector('.place-1 .initial')?.textContent).toBe('M');
});
