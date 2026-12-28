/* The filters on a phone: a row each, and one filter's values in place of the rows. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, tick, unmount, type ComponentProps } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import FacetRows from './FacetRows.svelte';

type Given = ComponentProps<typeof FacetRows>;

let box: HTMLElement;
let drawn: Record<string, unknown>;
let props: Given;
const toggle = vi.fn();

const values = createRawSnippet((key: () => string) => ({
	render: () => `<p class="values">${key()}</p>`
}));
const foot = createRawSnippet(() => ({ render: () => '<p class="kept">the saved filters</p>' }));

function draw(more: Partial<Given> = {}): void {
	props = reactiveProps({
		rows: [
			{ key: 'media', label: 'Media type', icon: 'camera_roll', chosen: [] },
			{
				key: 'tags',
				label: 'Tags',
				chosen: [
					{ value: 'beach', text: 'beach', refused: false },
					{ value: 'pier', text: 'pier', refused: true }
				]
			}
		],
		pins: { pinned: (key: string) => key === 'tags', toggle },
		greyed: [{ type: 'song', label: 'Music', icon: 'music_note_2', why: 'not on this page yet' }],
		opened: null,
		saved: 0,
		editing: false,
		values,
		foot,
		...more
	} as Given);
	drawn = mount(FacetRows, { target: box, props }) as Record<string, unknown>;
	flushSync();
}

const row = (key: string) => box.querySelector<HTMLElement>(`[data-facet="${key}"]`)!;
const said = (key: string) => words(row(key).querySelector('.says'));

async function settle(): Promise<void> {
	flushSync();
	await tick();
	await tick();
	flushSync();
}

beforeEach(() => {
	box = document.body.appendChild(document.createElement('div'));
	box.setAttribute('data-scroll-area-viewport', '');
	box.scrollTo = ((to: ScrollToOptions) => (box.scrollTop = to.top ?? 0)) as typeof box.scrollTo;
});

afterEach(() => {
	unmount(drawn);
	document.body.replaceChildren();
	toggle.mockReset();
});

it('says what is chosen in each filter, a refused value struck and read as refused', () => {
	draw();
	expect(said('media')).toBe('Any');
	expect(said('tags')).toBe('beach, not pier');
	expect(row('tags').querySelector('.refused')?.textContent).toContain('pier');
	expect(said('saved')).toBe('');
	expect(words(box.querySelector('.greyed .why'))).toBe('not on this page yet');
});

it('opens one filter from its top, and goes back to the rows where they were left', async () => {
	draw();
	box.scrollTop = 340;
	row('tags').click();
	await settle();
	expect(words(box.querySelector('.values'))).toBe('tags');
	expect(words(box.querySelector('h3'))).toBe('Tags');
	expect([box.scrollTop, box.querySelector('ul')]).toEqual([0, null]);
	const back = box.querySelector<HTMLElement>('[aria-label="Back to all filters"]')!;
	expect(document.activeElement).toBe(back);

	back.click();
	await settle();
	expect(box.scrollTop).toBe(340);
	expect(document.activeElement).toBe(row('tags'));
});

it('answers Escape by going back, and leaves it alone on the rows', async () => {
	draw();
	row('media').click();
	await settle();
	const press = () => {
		const key = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
		document.body.dispatchEvent(key);
		return key.defaultPrevented;
	};
	expect(press()).toBe(true);
	await settle();
	expect(box.querySelector('.values')).toBeNull();
	expect(press()).toBe(false);
});

it("takes a phone's Back while one filter is open, and leaves it to the sheet on the rows", async () => {
	phoneWidth.yes = true;
	hasCloseWatcher();
	draw();
	expect(pressBack()).toBe(false);
	row('media').click();
	await settle();
	expect(pressBack()).toBe(true);
	await settle();
	expect(row('media')).not.toBeNull();
	expect(document.activeElement).toBe(row('media'));
	expect(pressBack()).toBe(false);
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
});

it('counts the saved filters, and draws them under the rows while one is edited', async () => {
	draw({ saved: 3 });
	expect(said('saved')).toBe('3');
	row('saved').click();
	await settle();
	expect(words(box.querySelector('h3'))).toBe('Saved filters');
	expect(box.querySelector('.kept')).not.toBeNull();

	props.editing = true;
	await settle();
	expect(row('tags')).not.toBeNull();
	expect(row('saved')).toBeNull();
	expect(box.querySelector('.kept')).not.toBeNull();
});

it('pins a filter from its row without opening it, and keeps the focus on the pin that moved', async () => {
	draw();
	const pin = (name: string) => box.querySelector<HTMLElement>(`button[aria-label="${name}"]`);
	expect(pin('Unpin Tags')?.getAttribute('aria-pressed')).toBe('true');
	expect(row('saved').parentElement?.querySelector('.pin')).toBeNull();

	toggle.mockImplementation(() => (props.rows = [...props.rows].reverse()));
	pin('Pin Media type to the top')!.click();
	await settle();
	expect(toggle).toHaveBeenCalledExactlyOnceWith('media');
	expect(box.querySelector('.values')).toBeNull();
	expect(document.activeElement).toBe(pin('Pin Media type to the top'));
});

it('has no row for saved filters where the wall keeps none', () => {
	draw({ foot: undefined });
	expect(row('saved')).toBeNull();
});
