import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import GrantedKindList from './GrantedKindList.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

const NOW = Math.floor(Date.now() / 1000);

const thing = (id: string, over: object = {}) => ({
	id,
	name: `thing ${id}`,
	within: null,
	place: null,
	created_at: NOW - 3 * 86400,
	files: 7,
	hidden_files: 0,
	hidden: false,
	restricted: false,
	direct: true,
	through: [],
	...over
});

const onedit = vi.fn();

function draw(effect: ComponentProps<typeof GrantedKindList>['effect']): void {
	drawn = mount(GrantedKindList, {
		target: document.body,
		props: {
			user: 'u2',
			kind: 'person',
			effect,
			total: 3,
			noun: ['Person', 'people'],
			onedit
		}
	}) as Record<string, unknown>;
}

async function details(): Promise<string[]> {
	await until(() => document.querySelector('.thing'));
	return [...document.querySelectorAll('.thing .detail')].map(words);
}

it('says which groups a thing reached a guest through, and whether it was given directly too', async () => {
	vi.spyOn(api, 'get').mockResolvedValue({
		items: [
			thing('p1', { direct: false, through: ['harbor crew'] }),
			thing('p2', { through: ['harbor crew', 'night crew'] }),
			thing('p3')
		]
	} as never);
	draw('share');

	expect(await details()).toEqual([
		'7 files. Shared 3 days ago. Through harbor crew',
		'7 files. Shared 3 days ago. Directly. Through harbor crew and night crew',
		'7 files. Shared 3 days ago'
	]);
});

it('opens the sharing of the thing pressed', async () => {
	vi.spyOn(api, 'get').mockResolvedValue({ items: [thing('p1'), thing('p2')] } as never);
	draw('share');
	const press = await until(() =>
		document.querySelector<HTMLButtonElement>('button[aria-label="Edit sharing for thing p2"]')
	);

	press.click();
	expect(onedit).toHaveBeenCalledExactlyOnceWith({ type: 'person', id: 'p2', label: 'thing p2' });
});

it('says how a restriction reached them, and counts no files for it', async () => {
	vi.spyOn(api, 'get').mockResolvedValue({
		items: [thing('p1', { direct: false, through: ['harbor crew'] })]
	} as never);
	draw('restrict');

	expect(await details()).toEqual(['Restricted 3 days ago. Through harbor crew']);
});

it('says a list that could not be loaded', async () => {
	vi.spyOn(api, 'get').mockRejectedValue(new Error('no answer'));
	draw('share');

	await until(() => document.body.textContent?.includes("This list couldn't be loaded."));
	expect(document.querySelector('.thing')).toBeNull();
});
