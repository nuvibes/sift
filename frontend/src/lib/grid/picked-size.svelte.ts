/* SPDX-License-Identifier: AGPL-3.0-or-later */
/*
 * How big the picked files are, for the selection bar: asked a moment after the last pick, the
 * answer for an older pick stopped, and nothing said when the server could not size every file.
 */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

/** How long after the last pick the size is asked, so a run of clicks asks once. */
export const SIZE_PAUSE_MS = 150;

/** The most ids one question may name: the server's cap (`MembershipAsk`), so a big pick is split. */
const MOST_PER_ASK = 500;

/** `/assets/sizes`: the bytes of the files the asker may see, and how many of them had a size. */
type SizeAnswer = components['schemas']['SelectionSize'];

export class PickedSize {
	/** The total, only when every file asked about was counted; absent while unknown. */
	bytes = $state<number | undefined>(undefined);
	/** An answer for a newer pick is on its way, so `bytes` describes an older one. */
	asking = $state(false);

	#pause: number;
	#key = '';
	#timer: ReturnType<typeof setTimeout> | undefined;
	#out: AbortController | null = null;

	constructor(pause: number = SIZE_PAUSE_MS) {
		this.#pause = pause;
	}

	/** The two `ActionBar` props, to spread onto it. */
	get bar(): { size: number | undefined; sizing: boolean } {
		return { size: this.bytes, sizing: this.asking };
	}

	/** Ask about these files, unless they are the ones last asked about. */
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

	/** Stop asking: the screen holding the bar has gone. */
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
			/* A file left out (not there, not the asker's, or locked in Hidden) leaves no total. */
			total = counted === wanted.length ? bytes : undefined;
		} catch {
			// No size rather than a wrong one.
		}
		if (out.signal.aborted) return;
		this.#out = null;
		this.bytes = total;
		this.asking = false;
	}
}

/** A `PickedSize` that follows `ids` for as long as the component calling it lives. */
export function pickedSize(ids: () => readonly string[]): PickedSize {
	const sized = new PickedSize();
	/* Before the bar is drawn, so a new count is never drawn beside the old pick's size. */
	$effect.pre(() => sized.ask(ids()));
	$effect(() => () => sized.stop());
	return sized;
}
