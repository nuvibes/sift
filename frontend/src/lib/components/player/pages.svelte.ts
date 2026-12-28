// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * The run as a column of pages a finger drags on a phone: where the file on the stage has been
 * carried to, the page that covers the stage from the end of a turn until the next file has a
 * picture, and the two ways across, out of the viewer and to what is known about the file.
 */
import type { SwipeTargets, SwipeWay } from './swipe';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { durationToken, motion } from '$lib/shell/motion.svelte';

/** The file beside this one, null where the list cannot name it (Shuffle draws it at the step). */
type Beside = string | null;

export interface Page {
	id: Beside;
	place: SwipeWay | 'here';
}

type Besides = { previous: Beside; next: Beside };

/** The viewer whose pages these are, read when a finger asks. */
interface Viewer {
	id(): string;
	beside(): Besides;
	/** The step that way as a key takes it, or undefined where there is no file. */
	step(way: SwipeWay): (() => void) | undefined;
	/** The step to a file already carried in; false where there turned out to be none. */
	carried(): ((way: SwipeWay) => Promise<boolean>) | undefined;
	/** Taken by the finger this far towards the way out, 0 for let go of. */
	pulled(x: number): void;
	close(): void;
	/** Open what is known about the file, or undefined where nothing may be. */
	info(): (() => void) | undefined;
}

/* `--dur-fast`'s number, for a document without the stylesheet. */
const TURN_MS = 140;

export class Pages {
	/* In screen pixels, from where the file rests. */
	#x = $state(0);
	#y = $state(0);
	/* A whole page up or down, in the stage's own height, whatever that is. */
	#page = $state(0);
	#cover = $state.raw<{ id: Beside; from: string } | null>(null);
	#timer: ReturnType<typeof setTimeout> | null = null;
	#viewer: Viewer;

	constructor(viewer: Viewer) {
		this.#viewer = viewer;
	}

	/** On its way by itself: a finger is not heard until the step is taken, or it would be twice. */
	turning = $state(false);
	/** Easing rather than under a finger. */
	gliding = $state(false);

	/** What the stage's content is moved by, or null at rest: a transform re-anchors what it holds. */
	get carry(): string | null {
		return this.gliding || this.#x !== 0 || this.#y !== 0
			? `translate(${this.#x}px, ${this.#page === 0 ? `${this.#y}px` : `${this.#page * 100}%`})`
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

	/** The pages to draw round the file, the covering one keeping its place in the list by its id. */
	drawn(): Page[] {
		const beside = this.#viewer.beside();
		const pages: Page[] = this.#cover ? [{ id: this.#cover.id, place: 'here' }] : [];
		for (const place of ['previous', 'next'] as const) {
			const id = beside[place];
			if (id !== null && !pages.some((page) => page.id === id)) pages.push({ id, place });
		}
		return pages;
	}

	/** What a finger on the stage may do, none of it while the picture is magnified. */
	targets(magnified: boolean): SwipeTargets {
		return {
			live: phoneWidth.yes && !this.turning && !magnified,
			next: this.#viewer.step('next') !== undefined,
			previous: this.#viewer.step('previous') !== undefined,
			info: this.#infoHere() !== undefined,
			follow: (x, y) => this.#follow(x, y),
			land: (way) => void this.#land(way)
		};
	}

	/* A filled screen draws the stage alone: a sheet there would open unseen, and the viewer round the
	   stage cannot be seen to go with the finger, so the picture does. */
	#infoHere(): (() => void) | undefined {
		return document.fullscreenElement ? undefined : this.#viewer.info();
	}

	#follow(x: number, y: number): void {
		if (motion.reduced) return;
		this.#stop();
		const out = document.fullscreenElement ? 0 : Math.max(0, x);
		this.#viewer.pulled(out);
		this.#x = x - out;
		this.#y = y;
	}

	async #land(way: Parameters<SwipeTargets['land']>[0]): Promise<void> {
		if (way === 'close') return this.#viewer.close();
		if (way === null || way === 'info') {
			this.#viewer.pulled(0);
			if (way === 'info') this.#infoHere()?.();
			return this.#glide(0);
		}
		const step = this.#viewer.carried();
		if (motion.reduced || !step) return this.#viewer.step(way)?.();
		return this.#turn(way, () => step(way));
	}

	/**
	 * The rest of the way to the page beside, which then covers the stage while `step` goes to its
	 * file; taken off again where there turned out to be none.
	 */
	async #turn(way: SwipeWay, step: () => Promise<boolean>): Promise<void> {
		const cover = { id: this.#viewer.beside()[way], from: this.#viewer.id() };
		this.turning = true;
		await this.#glide(way === 'next' ? -1 : 1);
		this.#cover = cover;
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

	/** Ease to a page away, up or down, or to rest at 0. */
	#glide(page: -1 | 0 | 1): Promise<void> {
		this.#stop();
		this.gliding = true;
		this.#x = 0;
		this.#y = 0;
		this.#page = page;
		return new Promise((landed) => {
			this.#timer = setTimeout(
				() => {
					this.#stop();
					this.#page = 0;
					landed();
				},
				durationToken('--dur-fast', TURN_MS)
			);
		});
	}
}
