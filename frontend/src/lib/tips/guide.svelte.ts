import { untrack } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { markSeen, seenFor } from '$lib/shell/interface-state.svelte';
import { tourOf, type TourId, type TourStep } from './tours';

export function anchorOf(step: TourStep): HTMLElement | null {
	const every = [...document.querySelectorAll<HTMLElement>(`[data-tip="${step.at}"]`)];
	const shows = (one: HTMLElement) => one.checkVisibility?.({ visibilityProperty: true }) ?? true;
	return every.find(shows) ?? (phoneWidth.yes ? null : (every[0] ?? null));
}

class Guide {
	#running = $state<{ id: TourId; steps: readonly TourStep[]; at: number } | null>(null);

	get tour(): TourId | null {
		return this.#running?.id ?? null;
	}

	get step(): TourStep | null {
		const run = this.#running;
		return run ? run.steps[run.at] : null;
	}

	get at(): number {
		return this.#running?.at ?? 0;
	}

	get count(): number {
		return this.#running?.steps.length ?? 0;
	}

	async offer(id: TourId): Promise<void> {
		if (!tourOf(id).on || untrack(() => this.#running) !== null) return;
		try {
			if ((await seenFor(id)) !== null) return;
		} catch {
			return;
		}
		this.start(id);
	}

	start(id: TourId): void {
		const steps = tourOf(id).steps.filter((one) => anchorOf(one) !== null);
		this.#running = steps.length > 0 ? { id, steps, at: 0 } : null;
	}

	next(): void {
		const run = this.#running;
		if (!run) return;
		if (run.at + 1 >= run.steps.length) this.end();
		else this.#running = { ...run, at: run.at + 1 };
	}

	back(): void {
		const run = this.#running;
		if (run && run.at > 0) this.#running = { ...run, at: run.at - 1 };
	}

	end(): void {
		const run = this.#running;
		if (!run) return;
		markSeen(run.id, 'seen');
		this.#running = null;
	}

	again(id: TourId): void {
		markSeen(id, '');
		this.#running = null;
		tourOf(id).opens?.();
	}
}

export const guide = new Guide();
