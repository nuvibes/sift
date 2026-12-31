/* When the previews of a wall's tiles play. */
import { SvelteSet } from 'svelte/reactivity';

/* Whether previews play under the pointer alone, or everywhere they can be seen. Not kept. */
class GridAutoplay {
	mode = $state<'hover' | 'visible'>('hover');

	/* A count per wall, so a wall that goes away takes its share with it. */
	#walls = new SvelteSet<() => number>();

	toggle(): void {
		this.mode = this.mode === 'hover' ? 'visible' : 'hover';
	}

	/* How many previews are playing NOW, counted off the walls' slots, which follow the scroll. */
	get playing(): number {
		let total = 0;
		for (const moving of this.#walls) total += moving();
		return total;
	}

	/** Count one wall's moving previews for as long as it is drawn. Returns the way to stop. */
	counts(moving: () => number): () => void {
		this.#walls.add(moving);
		return () => this.#walls.delete(moving);
	}
}

/** Where the press goes first (a tooltip is read just before pressing), then how many move. */
export function previewWords(
	mode: 'hover' | 'visible',
	playing: number,
	cap: number
): { label: string; hint: string } {
	if (mode === 'hover') {
		const label = 'Preview everything visible';
		return { label, hint: label };
	}
	const label = 'Preview on hover';
	const now =
		playing === 0
			? 'No previews are playing.'
			: playing === 1
				? '1 preview is playing.'
				: `${playing} previews are playing.`;
	const ceiling =
		playing >= cap ? ` Sift plays up to ${cap} at the same time, to keep the page responsive.` : '';
	return { label, hint: `${label}. ${now}${ceiling}` };
}

export const gridAutoplay = new GridAutoplay();
