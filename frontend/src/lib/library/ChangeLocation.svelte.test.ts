import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { COPY } from '$lib/settings-ui/Library.search';
import ChangeLocation from './ChangeLocation.svelte';
import { oneFolder } from './change-location.svelte';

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

it("opened from one folder's menu, names that folder and checks it alone", async () => {
	const post = vi.mocked(api.post);
	mounted = mount(ChangeLocation, {
		target: document.body,
		props: { open: true, ...oneFolder({ id: 'clips', path: `${PLACE}\\clips` }) }
	});
	flushSync();
	const [was, now] = [...document.querySelectorAll<HTMLInputElement>('.places input')];
	expect(was.value).toBe(`${PLACE}\\clips`);
	now.value = '\\\\other\\Stash\\clips';
	now.dispatchEvent(new Event('input', { bubbles: true }));
	was.closest('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	const boxes = () => [...document.querySelectorAll('.relocate-folder [role="checkbox"]')];
	await vi.waitFor(() => {
		flushSync();
		expect(boxes()).toHaveLength(2);
	});
	expect(boxes().map((one) => one.getAttribute('aria-checked'))).toEqual(['false', 'true']);
	post.mockResolvedValue({ id: 'c', state: 'done', folders: [] });
	const check = [...document.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === COPY.check
	);
	check!.click();
	await vi.waitFor(() =>
		expect(post).toHaveBeenLastCalledWith('/library/roots/change-location/check', {
			body: {
				old_start: `${PLACE}\\clips`,
				new_start: '\\\\other\\Stash\\clips',
				root_ids: ['clips']
			}
		})
	);
});

it('closes on Cancel', async () => {
	mounted = mount(ChangeLocation, { target: document.body, props: { open: true, from: PLACE } });
	flushSync();
	const cancel = [...document.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === COPY.close
	);
	cancel!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.change-location')).toBeNull();
	});
});

it('ticks every folder when another old place is typed', async () => {
	expect(await ticked(['clips'], '\\\\nas')).toEqual([true, true]);
});
