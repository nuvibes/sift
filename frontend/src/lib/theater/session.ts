import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { newSittingId } from '$lib/player/sitting.svelte';

const LONGEST_MS = 7 * 24 * 60 * 60 * 1000;
const LONGEST_SOURCE = 1000;

export const BEAT_EVERY_MS = 20_000;

export type WallFacts = Required<
	Pick<components['schemas']['SessionReport'], 'layout' | 'cells' | 'arrangement' | 'sources'>
>;

export class TheaterSession {
	readonly id = newSittingId();
	#from = performance.now();
	#shown = new Set<string>();
	#ended = false;
	#beating: ReturnType<typeof setInterval> | undefined;

	shown(file: string): void {
		this.#shown.add(file);
	}

	get files(): number {
		return this.#shown.size;
	}

	open(): void {
		void api.post(`/theater/sessions/${this.id}`, { body: {} }).catch(() => {});
		this.#beat();
		this.#beating = setInterval(() => this.#beat(), BEAT_EVERY_MS);
	}

	#beat(): void {
		if (document.visibilityState === 'visible') void api.post('/theater/watching').catch(() => {});
	}

	close(facts: WallFacts): void {
		clearInterval(this.#beating);
		if (this.#ended) return;
		this.#ended = true;
		void api
			.post(`/theater/sessions/${this.id}`, {
				body: {
					elapsed_ms: Math.min(LONGEST_MS, Math.max(0, Math.round(performance.now() - this.#from))),
					ended: true,
					layout: facts.layout,
					cells: facts.cells,
					arrangement: facts.arrangement,
					sources: facts.sources?.map((source) => source.slice(0, LONGEST_SOURCE)) ?? null,
					files: this.files
				},
				keepalive: true
			})
			.catch(() => {});
	}
}
