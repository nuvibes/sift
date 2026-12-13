/*
 * Which tiles of a wall are mounted: those near what its scrolling box shows (`tilesNear`). A page
 * is several screenfuls, and a new order or a new question would otherwise build and throw away
 * every tile of all of them.
 */
import { tilesNear, viewInSteps, type Wall, type WallView } from './justify';

export class WallWindow {
	/** The box the tiles are placed in, whose top is where the wall's coordinates begin. */
	box = $state<HTMLElement | null>(null);
	#scroller: HTMLElement | null = null;
	#view = $state<WallView>({ top: 0, height: 0 });
	#wall: () => Wall;

	readonly near = $derived.by(() => tilesNear(this.#wall().tiles, this.#view));

	constructor(wall: () => Wall) {
		this.#wall = wall;
		/* The wall's box arrives after the frame's: measured again once it is there. */
		$effect(() => {
			if (this.box) this.look();
		});
	}

	/** Read what the box shows now. */
	look = (): void => {
		const scroller = this.#scroller;
		if (!scroller || !this.box) return;
		const top = scroller.getBoundingClientRect().top - this.box.getBoundingClientRect().top;
		const next = viewInSteps(top, scroller.clientHeight);
		if (next.top !== this.#view.top || next.height !== this.#view.height) this.#view = next;
	};

	/** Follow the scrolling box; the answer stops following it. Synchronous, so the tiles
	 *  scrolled to are mounted before the frame is painted. */
	listen(scroller: HTMLElement): () => void {
		this.#scroller = scroller;
		this.look();
		scroller.addEventListener('scroll', this.look, { passive: true });
		return () => scroller.removeEventListener('scroll', this.look);
	}
}
