/* The window a wall is drawn through, followed from the attachment that is handed its box. */
import { describe, expect, it, vi } from 'vitest';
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

describe('the focus, as the tiles are laid again', () => {
	/** A wall of one tile, `lay` standing where the list moves its tiles. */
	function wallOf(lay: (box: HTMLElement, tile: HTMLElement) => void) {
		const box = document.createElement('div');
		const tile = document.createElement('button');
		const elsewhere = document.createElement('button');
		box.append(document.createElement('button'), tile);
		document.body.append(box, elsewhere);
		const left = vi.fn();
		tile.addEventListener('blur', left);
		tile.addEventListener('focusout', left);
		let wall = $state.raw({ tiles: [], height: 9000 });
		let laid = 0;
		const stop = $effect.root(() => {
			const shown = new WallWindow(() => wall as never);
			shown.box = box;
			$effect.pre(() => {
				void shown.near;
				if (laid++ > 0) lay(box, tile);
			});
		});
		flushSync();
		tile.focus();
		return {
			tile,
			elsewhere,
			left,
			again() {
				wall = { tiles: [], height: 9000 };
				flushSync();
			},
			end() {
				stop();
				box.remove();
				elsewhere.remove();
			}
		};
	}

	/** Moved as a browser moves it: what it says of the focus comes in the middle of the move. */
	function moved(box: HTMLElement, tile: HTMLElement): void {
		tile.dispatchEvent(new FocusEvent('blur'));
		tile.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
		box.prepend(tile);
	}

	it('stays on a tile that is moved, which is not told it was left', () => {
		const at = wallOf(moved);
		at.again();
		expect(at.left).not.toHaveBeenCalled();
		expect(document.activeElement).toBe(at.tile);

		// Left by a person, it is told.
		at.elsewhere.focus();
		expect(at.left).toHaveBeenCalledTimes(2);
		at.end();
	});

	it('is not taken back from what it was given to meanwhile, nor asked of a tile that went', () => {
		const given = wallOf((_, tile) => {
			(document.body.lastElementChild as HTMLElement).focus();
			tile.parentElement!.prepend(tile);
		});
		given.again();
		expect(document.activeElement).toBe(given.elsewhere);
		expect(given.left).toHaveBeenCalledTimes(2);
		given.end();

		const went = wallOf((_, tile) => tile.remove());
		went.again();
		expect(document.activeElement).toBe(document.body);
		went.end();
	});
});
