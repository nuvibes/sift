// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * The run as a row of pages a finger drags on a phone: where the file on the stage has been carried
 * to, and the page that covers the stage from the end of a turn until the next file has a picture.
 */
import type { SwipeWay } from './swipe';

import { durationToken } from '$lib/shell/motion.svelte';

/** The file beside this one, null where the list cannot name it (Shuffle draws it at the step). */
type Beside = string | null;

export interface Page {
	id: Beside;
	place: SwipeWay | 'here';
}

/* `--dur-fast`'s number, for a document without the stylesheet. */
const TURN_MS = 140;

export class Pages {
	/* In screen pixels, from where the file rests. */
	#x = $state(0);
	#y = $state(0);
	#cover = $state.raw<{ id: Beside; from: string } | null>(null);
	#timer: ReturnType<typeof setTimeout> | null = null;

	/** On its way by itself: a finger is not heard until the step is taken, or it would be twice. */
	turning = $state(false);
	/** Easing rather than under a finger. */
	gliding = $state(false);

	/** What the stage's content is moved by, or null at rest: a transform re-anchors what it holds. */
	get carry(): string | null {
		return this.gliding || this.#x !== 0 || this.#y !== 0
			? `translate(${this.#x}px, ${this.#y}px)`
			: null;
	}

	/** How what is carried moves: under a finger it does not ease. */
	get glide(): string | null {
		return this.gliding ? 'transform var(--dur-fast) var(--ease)' : null;
	}

	/** Whether the page over the stage stands for this file and the stage has drawn it by now. */
	covers(id: string, drawn: string): boolean {
		return this.#cover !== null && this.#cover.from !== id && drawn === id;
	}

	/** The pages to draw round `beside`, the covering one keeping its place in the list by its id. */
	drawn(beside: { previous: Beside; next: Beside }): Page[] {
		const pages: Page[] = this.#cover ? [{ id: this.#cover.id, place: 'here' }] : [];
		for (const place of ['previous', 'next'] as const) {
			const id = beside[place];
			if (id !== null && !pages.some((page) => page.id === id)) pages.push({ id, place });
		}
		return pages;
	}

	/** Under the finger. */
	follow(x: number, y: number): void {
		this.#stop();
		this.#x = x;
		this.#y = y;
	}

	/** Back to where it rests. */
	back(): Promise<void> {
		return this.#glide(0);
	}

	/**
	 * The rest of the way to the page beside, which then covers the stage while `step` goes to its
	 * file; taken off again where there turned out to be none.
	 */
	async turn(
		way: SwipeWay,
		{ from, to, width }: { from: string; to: Beside; width: number },
		step: () => Promise<boolean>
	): Promise<void> {
		this.turning = true;
		await this.#glide(way === 'next' ? -width : width);
		this.#cover = { id: to, from };
		if (!(await step().catch(() => false))) this.uncover();
		this.turning = false;
	}

	/** The file underneath has its picture. */
	uncover(): void {
		this.#cover = null;
	}

	stop(): void {
		this.#stop();
		this.turning = false;
	}

	#stop(): void {
		if (this.#timer !== null) clearTimeout(this.#timer);
		this.#timer = null;
		this.gliding = false;
	}

	#glide(x: number): Promise<void> {
		this.#stop();
		this.gliding = true;
		this.#x = x;
		this.#y = 0;
		return new Promise((landed) => {
			this.#timer = setTimeout(
				() => {
					this.#stop();
					this.#x = 0;
					landed();
				},
				durationToken('--dur-fast', TURN_MS)
			);
		});
	}
}
