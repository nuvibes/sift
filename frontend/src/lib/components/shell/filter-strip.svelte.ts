/*
 * The row of chips in force, handed from the shell's bar to the screen on a phone held on its side.
 *
 * The bar stands over every screen, and there it would keep a quarter of the window from the one
 * thing that scrolls. So the frame on view draws the row at the top of its scrolling box, and the
 * bar draws it in its own place only where no frame does.
 */
import type { Snippet } from 'svelte';
import { untrack } from 'svelte';

class FilterStrip {
	/* Two frames are alive for a moment while one screen replaces another; the newest draws it. */
	#frames = $state.raw<symbol[]>([]);

	/** The row, while there is something in it. */
	row = $state.raw<Snippet | null>(null);

	/** Whether a frame draws it. */
	get taken(): boolean {
		return this.#frames.length > 0;
	}

	/** Draw it in this frame, until the answer is called. */
	take(frame: symbol): () => void {
		untrack(() => (this.#frames = [...this.#frames, frame]));
		return () => {
			this.#frames = untrack(() => this.#frames.filter((one) => one !== frame));
		};
	}

	/** The row, for the frame that draws it. */
	in(frame: symbol): Snippet | null {
		return this.#frames.at(-1) === frame ? this.row : null;
	}
}

export const filterStrip = new FilterStrip();
