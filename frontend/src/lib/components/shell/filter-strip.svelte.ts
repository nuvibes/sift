import type { Snippet } from 'svelte';
import { untrack } from 'svelte';

class FilterStrip {
	#frames = $state.raw<symbol[]>([]);

	row = $state.raw<Snippet | null>(null);

	get taken(): boolean {
		return this.#frames.length > 0;
	}

	take(frame: symbol): () => void {
		untrack(() => (this.#frames = [...this.#frames, frame]));
		return () => {
			this.#frames = untrack(() => this.#frames.filter((one) => one !== frame));
		};
	}

	in(frame: symbol): Snippet | null {
		return this.#frames.at(-1) === frame ? this.row : null;
	}
}

export const filterStrip = new FilterStrip();
