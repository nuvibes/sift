/* A pick for a swap taken back and put back, and a press on a card let go before it is a hold. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PRESS_HOLD_MS, TILE_ID } from '$lib/components/common/tile-gesture.svelte';
import { swapMode } from './mode.svelte';
import {
	cardSweep,
	SWAP_ID,
	SWAP_KIND,
	SWAP_NAME,
	SwapSelection,
	type SwapRow
} from './sweep.svelte';

const ROWS: SwapRow[] = ['r1', 'r2', 'r3'].map((id) => ({
	id,
	file: `file-${id}`,
	name: `${id}.mp4`,
	concealed: id === 'r3'
}));

const picked = () => swapMode.picks.map((one) => `${one.kind} ${one.id}`);

beforeEach(() => swapMode.enter());

afterEach(() => {
	swapMode.leave();
	document.body.innerHTML = '';
	vi.useRealTimers();
});

describe('taking a pick back', () => {
	it('takes it out of the swap, and putting it back puts it in again', () => {
		const picks = new SwapSelection(() => ROWS);
		picks.toggle('r1');
		picks.toggle('r2');

		expect(picks.undo()).toBe(true);
		expect(picked()).toEqual(['asset file-r1']);

		expect(picks.redo()).toBe(true);
		expect(picked()).toEqual(['asset file-r1', 'asset file-r2']);
	});

	it('does nothing to the swap where there is nothing to take back', () => {
		swapMode.takeMany([{ kind: 'person', id: 'p1', name: 'quillmoss' }]);
		swapMode.takeMany([{ kind: 'asset', id: 'file-r1', name: 'r1.mp4' }]);
		const picks = new SwapSelection(() => ROWS);

		expect(picks.undo()).toBe(false);
		expect(picks.redo()).toBe(false);

		expect(picked()).toEqual(['person p1', 'asset file-r1']);
	});

	it('leaves alone what was picked on another wall', () => {
		swapMode.takeMany([{ kind: 'person', id: 'p1', name: 'quillmoss' }]);
		const picks = new SwapSelection(() => ROWS);
		picks.toggle('r1');

		picks.undo();

		expect(picked()).toEqual(['person p1']);
	});
});

describe('a press on a card', () => {
	function card(id: string) {
		const drawn = document.body.appendChild(document.createElement('div'));
		drawn.setAttribute(TILE_ID, id);
		drawn.setAttribute(SWAP_KIND, 'person');
		drawn.setAttribute(SWAP_ID, id);
		drawn.setAttribute(SWAP_NAME, `the ${id}`);
	}
	const press = () => cardSweep.pressStart('p1', new PointerEvent('pointerdown', { button: 0 }));

	beforeEach(() => {
		vi.useFakeTimers();
		card('p1');
		card('p2');
	});

	it('picks the card once it is held', () => {
		press();
		vi.advanceTimersByTime(PRESS_HOLD_MS);

		expect(picked()).toEqual(['person p1']);
		expect(swapMode.picks[0].name).toBe('the p1');
		window.dispatchEvent(new PointerEvent('pointerup'));
	});

	it('picks nothing when it is let go before that', () => {
		press();
		vi.advanceTimersByTime(PRESS_HOLD_MS - 50);
		cardSweep.pressEnd();
		vi.advanceTimersByTime(PRESS_HOLD_MS);

		expect(picked()).toEqual([]);
	});
});
