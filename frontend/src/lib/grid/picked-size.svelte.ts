/* SPDX-License-Identifier: AGPL-3.0-or-later */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export const SIZE_PAUSE_MS = 150;

const MOST_PER_ASK = 500;

type SizeAnswer = components['schemas']['SelectionSize'];

export class PickedSize {
	bytes = $state<number | undefined>(undefined);
	asking = $state(false);

	#pause: number;
	#key = '';
	#timer: ReturnType<typeof setTimeout> | undefined;
	#out: AbortController | null = null;

	constructor(pause: number = SIZE_PAUSE_MS) {
		this.#pause = pause;
	}

	get bar(): { size: number | undefined; sizing: boolean } {
		return { size: this.bytes, sizing: this.asking };
	}

	ask(ids: readonly string[]): void {
		const wanted = [...new Set(ids)].sort();
		const key = wanted.join(',');
		if (key === this.#key) return;
		this.#key = key;
		this.#halt();
		if (wanted.length === 0) {
			this.bytes = undefined;
			this.asking = false;
			return;
		}
		this.asking = true;
		this.#timer = setTimeout(() => void this.#fetch(wanted), this.#pause);
	}

	stop(): void {
		this.#halt();
		this.#key = '';
		this.asking = false;
	}

	#halt(): void {
		clearTimeout(this.#timer);
		this.#timer = undefined;
		this.#out?.abort();
		this.#out = null;
	}

	async #fetch(wanted: string[]): Promise<void> {
		const out = new AbortController();
		this.#out = out;
		let total: number | undefined;
		try {
			let bytes = 0;
			let counted = 0;
			for (let start = 0; start < wanted.length; start += MOST_PER_ASK) {
				const answer = await api.post<SizeAnswer>('/assets/sizes', {
					body: { asset_ids: wanted.slice(start, start + MOST_PER_ASK) },
					signal: out.signal
				});
				bytes += answer.size_bytes;
				counted += answer.counted;
			}
			total = counted === wanted.length ? bytes : undefined;
		} catch {}
		if (out.signal.aborted) return;
		this.#out = null;
		this.bytes = total;
		this.asking = false;
	}
}

export function pickedSize(ids: () => readonly string[]): PickedSize {
	const sized = new PickedSize();
	$effect.pre(() => sized.ask(ids()));
	$effect(() => () => sized.stop());
	return sized;
}
