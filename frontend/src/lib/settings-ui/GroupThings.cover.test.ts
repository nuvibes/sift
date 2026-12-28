import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { reactiveProps, words } from '$lib/design/testing.svelte';
import type { GroupThing, GroupThings as Page } from '$lib/library/guest-groups';
import GroupThings from './GroupThings.svelte';
import { GROUPS } from './Users.search';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

type Read = (limit: number, offset: number) => Promise<Page>;

const thing = (id: string, over: Partial<GroupThing> = {}): GroupThing => ({
	id,
	name: `thing ${id}`,
	kind: 'person',
	effect: 'share',
	guest: null,
	place: null,
	...over
});

function draw(read: Read): { read: Read; label: string } {
	const props = reactiveProps({ read, label: 'what they were given' });
	drawn = mount(GroupThings, { target: document.body, props }) as Record<string, unknown>;
	return props;
}

const until = (check: () => void) =>
	vi.waitFor(() => {
		flushSync();
		check();
	});

const more = () =>
	[...document.querySelectorAll('button')].find((one) => /^Show .* more$/.test(words(one)));

it('names each thing with a way to it, and says how it stands or who would lose it', async () => {
	draw(async () => ({
		total: 3,
		items: [
			thing('p1'),
			thing('p2', { effect: 'restrict' }),
			thing('p3', { id: null, name: null, guest: 'wrenfield' })
		]
	}));

	await until(() => expect(document.querySelectorAll('.thing')).toHaveLength(3));
	expect([...document.querySelectorAll('.thing')].map(words)).toEqual([
		`thing p1 ${GROUPS.shared}`,
		`thing p2 ${GROUPS.restricted}`,
		`A person ${GROUPS.lostBy('wrenfield')}`
	]);
	expect([...document.querySelectorAll('a')].map((one) => one.getAttribute('href'))).toEqual([
		'/people/p1',
		'/people/p2'
	]);
});

it('reads the next page after the ones it holds, once those are all shown', async () => {
	const read = vi.fn<Read>(async (limit, offset) => ({
		total: 60,
		items: Array.from({ length: Math.min(limit, 60 - offset) }, (_, at) => thing(`${offset + at}`))
	}));
	draw(read);
	await until(() => expect(more()).toBeDefined());
	expect(read).toHaveBeenCalledExactlyOnceWith(50, 0);

	await until(() => {
		const next = more();
		if (next && !next.disabled) next.click();
		expect(document.querySelectorAll('.thing')).toHaveLength(60);
	});

	expect(read).toHaveBeenLastCalledWith(60, 0);
	const names = [...document.querySelectorAll('.thing .name')].map(words);
	expect(names).toHaveLength(60);
	expect(names.at(-1)).toBe('thing 59');
});

it('stays as far open when what the group was given changes', async () => {
	const answer: Read = async (limit, offset) => ({
		total: 60,
		items: Array.from({ length: Math.min(limit, 60 - offset) }, () =>
			thing('', { id: null, name: null })
		)
	});
	const props = draw(answer);
	await until(() => {
		const next = more();
		if (next && !next.disabled) next.click();
		expect(document.querySelectorAll('.thing')).toHaveLength(60);
	});

	const again = vi.fn<Read>(answer);
	props.read = again;

	await until(() => expect(again).toHaveBeenCalledExactlyOnceWith(60, 0));
	await until(() => expect(document.querySelectorAll('.thing')).toHaveLength(60));
});

it('says a list that could not be read, and draws the next one handed to it', async () => {
	const props = draw(() => Promise.reject(new Error('no answer')));
	await until(() => expect(document.body.textContent).toContain(GROUPS.thingsNotLoaded));

	props.read = async () => ({ total: 1, items: [thing('p1')] });

	await until(() => expect(document.querySelectorAll('.thing')).toHaveLength(1));
	expect(document.body.textContent).not.toContain(GROUPS.thingsNotLoaded);
});
