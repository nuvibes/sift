/* The marks in a tile's corner, and what the keyboard and a failed still do. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import Tile from './Tile.svelte';
import { HIDDEN_WORDS, markFor } from '$lib/library/sharing-marks';

type Props = ComponentProps<typeof Tile>;

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

function draw(item: Partial<Props['item']>, over: Partial<Props> = {}): void {
	drawn = mount(Tile, {
		target: host,
		props: {
			item: { id: 'a1', media_type: 'image', ...item },
			width: 200,
			height: 200,
			thumbSrc: '/api/assets/a1/thumb',
			...over
		}
	});
	flushSync();
}

const tile = () => host.querySelector<HTMLButtonElement>('button.tile')!;
const marks = () => [...host.querySelectorAll<HTMLElement>('.marks .mark')];

async function hint(on: Element): Promise<string> {
	on.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
	return vi.waitFor(() => {
		flushSync();
		const said = document.querySelector('[role="tooltip"]')?.textContent;
		expect(said).toBeTruthy();
		return said!;
	});
}

it('plays for the keyboard as it does for the pointer: on focus, until focus leaves', async () => {
	const onhover = vi.fn();
	draw({}, { onhover });
	tile().dispatchEvent(new FocusEvent('focus'));
	expect(onhover.mock.calls).toEqual([['a1', true]]);
	tile().dispatchEvent(new FocusEvent('blur'));
	await Promise.resolve();
	expect(onhover.mock.calls).toEqual([
		['a1', true],
		['a1', false]
	]);

	// Left and come back to in one go, it has not been left.
	for (const type of ['focus', 'blur', 'focus']) tile().dispatchEvent(new FocusEvent(type));
	await Promise.resolve();
	expect(onhover).toHaveBeenLastCalledWith('a1', true);
});

/* A browser takes the focus off a tile as its list moves it, in the middle of the list's update: a
   row worked out there leaves the list following nothing. */
it('reads nothing of its row as the focus leaves it, and tells once that is over', async () => {
	const onhover = vi.fn();
	let read = 0;
	drawn = mount(Tile, {
		target: host,
		props: {
			get item() {
				read += 1;
				return { id: 'a1', media_type: 'image' };
			},
			width: 200,
			height: 200,
			onhover
		}
	});
	flushSync();
	tile().dispatchEvent(new FocusEvent('focus'));

	read = 0;
	tile().dispatchEvent(new FocusEvent('blur'));
	expect(read, 'how often the row was read').toBe(0);
	expect(onhover).toHaveBeenCalledTimes(1);
	await Promise.resolve();
	expect(onhover).toHaveBeenLastCalledWith('a1', false);
});

it('says why a still is not there, on hover, where there is a reason', async () => {
	draw({}, { thumbSrc: undefined, placeholder: 'No picture', reason: 'The file is damaged.' });
	const words = host.querySelector('.still')!;
	expect(words.getAttribute('aria-label')).toBe('No picture');
	expect(words.textContent).toContain('No picture');
	expect(await hint(words)).toContain('The file is damaged.');
});

it('marks a pinned file only on a wall that keeps pins at its top', async () => {
	draw({ pinned: true });
	expect(marks()).toHaveLength(0);
	unmount(drawn!);

	draw({ pinned: true }, { pinnable: true });
	expect(marks()).toHaveLength(1);
	expect(await hint(marks()[0])).toContain('Pinned to the top');
});

it.each([
	['shared', { shared: true, shared_here: true }, [false, false]],
	['shared with nobody who can sign in', { shared: true, guests_off: true }, [false, false]],
	['restricted', { restricted: true, restricted_here: true }, [true, false]],
	[
		'shared with some and refused to others',
		{ shared: true, restricted: true, shared_here: true },
		[false, true]
	]
])('opens sharing, and not the file, from the mark of a file %s', async (_how, facts, look) => {
	const onmark = vi.fn();
	const onopen = vi.fn();
	draw(facts, { onmark, onopen });

	const [mark] = marks();
	expect(mark.getAttribute('aria-label')).toMatch(/\. Open sharing$/);
	expect([mark.classList.contains('restricted'), mark.classList.contains('both')]).toEqual(look);
	const said = markFor(facts, { file: true })!;
	const hovered = await hint(mark);
	expect(hovered).toContain(said.verb);
	expect(hovered).toContain(said.sentence);
	mark.click();
	expect(onmark).toHaveBeenCalledExactlyOnceWith('a1');
	expect(onopen).not.toHaveBeenCalled();
});

it('opens what is hidden, and not sharing, from the mark of a hidden file', () => {
	const onmark = vi.fn();
	const onhidden = vi.fn();
	draw({ hidden: true }, { onmark, onhidden });

	const mark = host.querySelector<HTMLButtonElement>(
		`.marks button[aria-label="${HIDDEN_WORDS}. Open hidden"]`
	);
	mark?.click();
	expect(onhidden).toHaveBeenCalledExactlyOnceWith('a1');
	expect(onmark).not.toHaveBeenCalled();
});
