// SPDX-License-Identifier: AGPL-3.0-or-later
import type { SwipeTargets, SwipeWay } from './swipe';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { durationToken, motion } from '$lib/shell/motion.svelte';

type Beside = string | null;

export interface Page {
	id: Beside;
	place: SwipeWay | 'here';
}

type Besides = { previous: Beside; next: Beside };

interface Viewer {
	id(): string;
	beside(): Besides;
	step(way: SwipeWay): (() => void) | undefined;
	carried(): ((way: SwipeWay) => Promise<boolean>) | undefined;
	pulled(x: number): void;
	close(): void;
	info(): (() => void) | undefined;
}

const TURN_MS = 140;

export class Pages {
	#x = $state(0);
	#y = $state(0);
	#page = $state(0);
	#cover = $state.raw<{ id: Beside; from: string } | null>(null);
	#timer: ReturnType<typeof setTimeout> | null = null;
	#viewer: Viewer;

	constructor(viewer: Viewer) {
		this.#viewer = viewer;
	}

	turning = $state(false);
	gliding = $state(false);

	get carry(): string | null {
		return this.gliding || this.#x !== 0 || this.#y !== 0
			? `translate(${this.#x}px, ${this.#page === 0 ? `${this.#y}px` : `${this.#page * 100}%`})`
			: null;
	}

	get glide(): string | null {
		return this.gliding ? 'transform var(--dur-fast) var(--ease)' : null;
	}

	covers(id: string, drawn: string): boolean {
		return this.#cover !== null && this.#cover.from !== id && drawn === id;
	}

	drawn(): Page[] {
		const beside = this.#viewer.beside();
		const pages: Page[] = this.#cover ? [{ id: this.#cover.id, place: 'here' }] : [];
		for (const place of ['previous', 'next'] as const) {
			const id = beside[place];
			if (id !== null && !pages.some((page) => page.id === id)) pages.push({ id, place });
		}
		return pages;
	}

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

	async #turn(way: SwipeWay, step: () => Promise<boolean>): Promise<void> {
		const cover = { id: this.#viewer.beside()[way], from: this.#viewer.id() };
		this.turning = true;
		await this.#glide(way === 'next' ? -1 : 1);
		this.#cover = cover;
		if (!(await step().catch(() => false))) this.uncover();
		this.turning = false;
	}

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
