import { SvelteSet } from 'svelte/reactivity';

class GridAutoplay {
	mode = $state<'hover' | 'visible'>('hover');

	#walls = new SvelteSet<() => number>();

	toggle(): void {
		this.mode = this.mode === 'hover' ? 'visible' : 'hover';
	}

	get playing(): number {
		let total = 0;
		for (const moving of this.#walls) total += moving();
		return total;
	}

	counts(moving: () => number): () => void {
		this.#walls.add(moving);
		return () => this.#walls.delete(moving);
	}
}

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
