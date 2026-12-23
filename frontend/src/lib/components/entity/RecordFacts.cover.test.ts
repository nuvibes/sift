/* Where a fact came from, said where the pointer rests on its value. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import RecordFacts from './RecordFacts.svelte';

vi.mock('$lib/entity/records.svelte', async (importOriginal) => {
	const real = await importOriginal<typeof import('$lib/entity/records.svelte')>();
	const field = (key: string) => ({
		key,
		label: key,
		kind: 'text',
		shown: 'record',
		links_to: null
	});
	class Standing extends real.Fields {
		override of(): never[] {
			return [field('career'), field('hair')] as never[];
		}
	}
	return { ...real, fields: new Standing() };
});

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

const rest = (on: Element) =>
	on.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));

it('says it for the fact it is known of', async () => {
	drawn = mount(RecordFacts, {
		target: document.body,
		props: {
			subject: 'person',
			values: { career: '2010 to 2015', hair: 'brown' },
			label: 'facts',
			given: { career: 'From the box' }
		}
	}) as Record<string, unknown>;
	flushSync();
	expect(words(document.body)).toContain('2010 to 2015');
	const targets = document.querySelectorAll('.target');
	expect([...targets].map(words)).toEqual(['2010 to 2015']);

	rest(targets[0].firstElementChild ?? targets[0]);

	await vi.waitFor(() => {
		flushSync();
		expect(words(document.querySelector('[role="tooltip"]'))).toBe('From the box');
	});
});
