import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import ChangeLocation from './ChangeLocation.svelte';

const PLACE = '\\\\nas\\Stash';
const folder = (id: string) => ({
	root_id: id,
	name: id,
	path: `${PLACE}\\${id}`,
	new_path: `\\\\other\\Stash\\${id}`
});

let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.spyOn(api, 'get').mockResolvedValue(null);
	vi.spyOn(api, 'post').mockResolvedValue({ folders: [folder('films'), folder('clips')] });
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

/** Open the sheet on `PLACE`, type the old place, press Find: which folders are ticked. */
async function ticked(picked: string[] | undefined, oldPlace = PLACE): Promise<boolean[]> {
	mounted = mount(ChangeLocation, {
		target: document.body,
		props: { open: true, from: PLACE, ...(picked ? { picked } : {}) }
	});
	flushSync();
	const [was, now] = [...document.querySelectorAll<HTMLInputElement>('.places input')];
	for (const [box, value] of [
		[was, oldPlace],
		[now, '\\\\other\\Stash']
	] as const) {
		box.value = value;
		box.dispatchEvent(new Event('input', { bubbles: true }));
	}
	was.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	const boxes = () => [...document.querySelectorAll('.relocate-folder [role="checkbox"]')];
	await vi.waitFor(() => {
		flushSync();
		expect(boxes()).toHaveLength(2);
	});
	return boxes().map((one) => one.getAttribute('aria-checked') === 'true');
}

it('ticks only the folders picked', async () => {
	expect(await ticked(['clips'])).toEqual([false, true]);
});

it('ticks every folder when none was picked', async () => {
	expect(await ticked(undefined)).toEqual([true, true]);
});

it('ticks every folder when another old place is typed', async () => {
	expect(await ticked(['clips'], '\\\\nas')).toEqual([true, true]);
});
