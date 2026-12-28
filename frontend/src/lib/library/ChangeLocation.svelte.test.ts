import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { pressWithMouse } from '../../test-setup';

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

/* The new place is pointed at in the folder sheet: the drives, then the copy's folder in one. */
const COPIED = '\\\\other\\Stash';
function listing(path?: string) {
	return {
		entries: path ? [] : [{ name: 'Stash', path: COPIED }],
		breadcrumb: path ? [{ name: 'Stash', path }] : [],
		path: path ?? '',
		file_count: 0,
		nothing_granted: false,
		writable: true,
		read_only_mount: false,
		files: []
	};
}

/* The select primitive captures the pointer, which jsdom does not implement. */
for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

beforeEach(() => {
	vi.spyOn(api, 'get').mockImplementation(async (path: string, init?: unknown) =>
		path === '/library/browse'
			? listing((init as { query?: { path?: string } } | undefined)?.query?.path)
			: null
	);
	vi.spyOn(api, 'post').mockResolvedValue({ folders: [folder('films'), folder('clips')] });
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

function button(words: string): HTMLButtonElement {
	const found = [...document.querySelectorAll<HTMLButtonElement>('button')].find((one) =>
		one.textContent?.trim().endsWith(words)
	);
	if (!found) throw new Error(`no button ${words}`);
	return found;
}

it('names the press that chooses the new place by its own word and its field', () => {
	mounted = mount(ChangeLocation, { target: document.body, props: { open: true, from: PLACE } });
	flushSync();
	expect(button(COPY.choose).getAttribute('aria-label')).toBe(`${COPY.choose} ${COPY.newPlace}`);
});

/** Choose the new place in the folder sheet: go into the copy on the list, then use it. */
async function chooseNewPlace(): Promise<void> {
	button(COPY.choose).click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.entry') ?? null).not.toBeNull();
	});
	document.querySelector<HTMLButtonElement>('.entry')!.click();
	await vi.waitFor(() => {
		flushSync();
		expect(button(COPY.useNew).disabled).toBe(false);
	});
	button(COPY.useNew).click();
	await vi.waitFor(() => {
		flushSync();
		expect(document.querySelector('.places')?.textContent).toContain('Stash');
	});
}

/** Choose a place above the folders as the old place: one of the places the select offers. */
function chooseOldPlace(place: string): void {
	pressWithMouse(document.querySelector('.places .ui-select'));
	flushSync();
	const item = [...document.querySelectorAll('.ui-select-item-label')].find(
		(one) => one.textContent?.trim() === place
	);
	if (!item) throw new Error(`no place ${place}`);
	pressWithMouse(item.closest('.ui-select-item'));
	flushSync();
}

/** Open the sheet on `PLACE`, choose the places, press Find: which folders are ticked. */
async function ticked(
	picked: string[] | undefined,
	oldPlace = PLACE,
	from = PLACE
): Promise<boolean[]> {
	mounted = mount(ChangeLocation, {
		target: document.body,
		props: { open: true, from, ...(picked ? { picked } : {}) }
	});
	flushSync();
	expect(document.querySelector('.places input'), 'no path is typed').toBeNull();
	if (oldPlace !== from) chooseOldPlace(oldPlace);
	await chooseNewPlace();
	button(COPY.find).click();
	const boxes = () => [...document.querySelectorAll('.relocate-folder [role="checkbox"]')];
	await vi.waitFor(() => {
		flushSync();
		expect(boxes()).toHaveLength(2);
	});
	return boxes().map((one) => one.getAttribute('aria-checked') === 'true');
}

it('says why somebody would change a location, and keeps the copying advice folded', () => {
	mounted = mount(ChangeLocation, { target: document.body, props: { open: true, from: PLACE } });
	flushSync();
	expect(document.body.textContent).toContain(COPY.lede);
	const folded = document.querySelector('.change-location details');
	expect(folded?.hasAttribute('open')).toBe(false);
	expect(folded?.textContent).toContain(COPY.more);
});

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
	expect(document.querySelector('.places .ui-select')?.textContent).toContain(`${PLACE}\\clips`);
	await chooseNewPlace();
	button(COPY.find).click();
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
				new_start: COPIED,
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

it('ticks every folder when a place above them is chosen', async () => {
	expect(await ticked(['clips'], PLACE, `${PLACE}\\clips`)).toEqual([true, true]);
});

it('stands the tick to go on between the folders and the presses, as one label', async () => {
	await ticked(undefined);
	vi.mocked(api.post).mockResolvedValue({
		id: 'k1',
		state: 'done',
		folders: ['films', 'clips'].map((id) => ({
			root_id: id,
			name: id,
			state: 'done',
			verdict: 'some_missing',
			said: '3 files are missing.',
			said_pieces: [],
			which: []
		}))
	});
	button(COPY.check).click();
	const label = await vi.waitFor(() => {
		flushSync();
		const found = document.querySelector<HTMLElement>('.planned > label.go-on');
		expect(found).not.toBeNull();
		return found!;
	});
	expect(label.previousElementSibling?.classList.contains('relocate-folders')).toBe(true);
	expect(label.nextElementSibling?.classList.contains('buttons')).toBe(true);
	label.querySelector<HTMLElement>('.quiet')!.click();
	flushSync();
	expect(label.querySelector('[role="checkbox"]')?.getAttribute('aria-checked')).toBe('true');
	const sheet = readFileSync(resolve('src/app.css'), 'utf8');
	expect(sheet).toMatch(/\.sheet \.buttons \{[^}]*flex-wrap: wrap;/);
});
