/* The window a wall is drawn through, followed from the attachment that is handed its box. */
import { expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';
import { WallWindow } from './wall-window.svelte';

it('goes on following one box as its view moves, so no listener misses a scroll', () => {
	const scroller = document.createElement('div');
	const box = document.createElement('div');
	scroller.append(box);
	Object.defineProperty(scroller, 'clientHeight', { value: 600 });
	box.getBoundingClientRect = () => new DOMRect(0, -scroller.scrollTop, 300, 9000);
	const followed = vi.fn();
	let shown!: WallWindow;
	const stop = $effect.root(() => {
		shown = new WallWindow(() => ({ tiles: [], height: 9000 }) as never);
		shown.box = box;
		$effect(() => {
			followed();
			const forget = shown.listen(scroller);
			shown.look();
			return forget;
		});
	});
	flushSync();
	expect(followed).toHaveBeenCalledTimes(1);

	scroller.scrollTop = 1500;
	scroller.dispatchEvent(new Event('scroll'));
	flushSync();
	expect(shown.view.top).toBeGreaterThan(0);
	expect(followed).toHaveBeenCalledTimes(1);
	stop();
});
