import { browser } from '$app/env';
import { SvelteMap } from 'svelte/reactivity';

export const VIDEO_POOL_CAP = 4;

export const VISIBLE_POOL_CAP = 48;

const ROOT_MARGIN = '300px 0px';

const ON_SCREEN_THRESHOLDS = [0, 0.25, 0.6, 1];

export const READY_PREVIEW_CAP = 24;

type VisibilityListener = (visible: boolean, ratio: number) => void;

export class ViewportWatcher {
	#near: IntersectionObserver | null = null;
	#seen: IntersectionObserver | null = null;
	#listeners = new Map<Element, VisibilityListener>();
	#states = new Map<Element, { near: boolean; seen: number }>();

	get observerCount(): number {
		return (this.#near ? 1 : 0) + (this.#seen ? 1 : 0);
	}

	get watchedCount(): number {
		return this.#listeners.size;
	}

	watch(element: Element, listener: VisibilityListener): () => void {
		this.#listeners.set(element, listener);
		this.#states.set(element, { near: false, seen: 0 });
		if (this.#ensure()) {
			this.#near?.observe(element);
			this.#seen?.observe(element);
		}

		return () => {
			this.#listeners.delete(element);
			this.#states.delete(element);
			this.#near?.unobserve(element);
			this.#seen?.unobserve(element);
		};
	}

	disconnect(): void {
		this.#near?.disconnect();
		this.#seen?.disconnect();
		this.#near = null;
		this.#seen = null;
		this.#listeners.clear();
		this.#states.clear();
	}

	#told(entry: IntersectionObserverEntry, which: 'near' | 'seen'): void {
		const state = this.#states.get(entry.target);
		if (!state) return;
		if (which === 'near') state.near = entry.isIntersecting;
		else state.seen = entry.isIntersecting ? entry.intersectionRatio : 0;
		if (state.seen > 0) state.near = true;
		this.#listeners.get(entry.target)?.(state.near, state.seen);
	}

	#ensure(): boolean {
		if (this.#near && this.#seen) return true;
		if (!browser || typeof IntersectionObserver === 'undefined') return false;

		this.#near = new IntersectionObserver(
			(entries) => {
				for (const entry of entries) this.#told(entry, 'near');
			},
			{ rootMargin: ROOT_MARGIN, threshold: [0] }
		);
		this.#seen = new IntersectionObserver(
			(entries) => {
				for (const entry of entries) this.#told(entry, 'seen');
			},
			{ threshold: ON_SCREEN_THRESHOLDS }
		);
		return true;
	}
}

export const HOVER_RANK = 2;

export class VideoPool {
	#cap: number;
	#holders = new SvelteMap<string, number>();

	constructor(cap: number = VIDEO_POOL_CAP) {
		this.#cap = cap;
	}

	get cap(): number {
		return this.#cap;
	}

	resize(cap: number): void {
		this.#cap = Math.max(1, Math.floor(cap));
		while (this.#holders.size > this.#cap) {
			let weakestId: string | null = null;
			let weakestRank = Number.POSITIVE_INFINITY;
			for (const [held, heldRank] of this.#holders) {
				if (heldRank < weakestRank) {
					weakestId = held;
					weakestRank = heldRank;
				}
			}
			if (weakestId === null) return;
			this.#holders.delete(weakestId);
		}
	}

	get size(): number {
		return this.#holders.size;
	}

	holds(id: string): boolean {
		return this.#holders.has(id);
	}

	moving(moving: (id: string) => boolean): number {
		let count = 0;
		for (const id of this.#holders.keys()) if (moving(id)) count += 1;
		return count;
	}

	claim(id: string, rank: number): boolean {
		if (this.#holders.has(id)) {
			this.#holders.set(id, rank);
			return true;
		}

		if (this.#holders.size < this.#cap) {
			this.#holders.set(id, rank);
			return true;
		}

		let weakestId: string | null = null;
		let weakestRank = rank;
		for (const [held, heldRank] of this.#holders) {
			if (heldRank < weakestRank) {
				weakestId = held;
				weakestRank = heldRank;
			}
		}

		if (weakestId === null) return false;

		this.#holders.delete(weakestId);
		this.#holders.set(id, rank);
		return true;
	}

	release(id: string): void {
		this.#holders.delete(id);
	}

	clear(): void {
		this.#holders.clear();
	}
}

export class PreviewLoader {
	#inFlight = new Map<string, AbortController>();
	#ready = new SvelteMap<string, string>();
	#fetchedFrom = new Map<string, string>();
	#missing = new Map<string, string>();
	#cap: number;
	#keep: (id: string) => boolean;

	constructor(cap: number = READY_PREVIEW_CAP, keep: (id: string) => boolean = () => false) {
		this.#cap = cap;
		this.#keep = keep;
	}

	get inFlightCount(): number {
		return this.#inFlight.size;
	}

	get readyCount(): number {
		return this.#ready.size;
	}

	urlFor(id: string): string | undefined {
		return this.#ready.get(id);
	}

	async prefetch(id: string, source: string, fetcher: typeof fetch = fetch): Promise<void> {
		if (this.#ready.has(id) && this.#fetchedFrom.get(id) === source) {
			const url = this.#ready.get(id) as string;
			this.#ready.delete(id);
			this.#ready.set(id, url);
			return;
		}
		if (this.#inFlight.has(id) || this.#missing.get(id) === source) return;

		const controller = new AbortController();
		this.#inFlight.set(id, controller);

		try {
			const response = await fetcher(source, { signal: controller.signal });
			if (!response.ok) {
				this.#missing.set(id, source);
				return;
			}
			const blob = await response.blob();
			if (controller.signal.aborted) return;
			const before = this.#ready.get(id);
			if (before !== undefined) {
				URL.revokeObjectURL(before);
				this.#ready.delete(id);
			}
			this.#ready.set(id, URL.createObjectURL(blob));
			this.#fetchedFrom.set(id, source);
			this.#evictDownTo();
		} catch {
		} finally {
			if (this.#inFlight.get(id) === controller) this.#inFlight.delete(id);
		}
	}

	cancel(id: string): void {
		const controller = this.#inFlight.get(id);
		if (!controller) return;
		controller.abort();
		this.#inFlight.delete(id);
	}

	forget(id?: string): void {
		if (id === undefined) this.#missing.clear();
		else this.#missing.delete(id);
	}

	#evictDownTo(): void {
		if (this.#ready.size <= this.#cap) return;
		for (const [id, url] of [...this.#ready]) {
			if (this.#ready.size <= this.#cap) return;
			if (this.#keep(id)) continue;
			URL.revokeObjectURL(url);
			this.#ready.delete(id);
			this.#fetchedFrom.delete(id);
		}
	}

	dispose(): void {
		for (const controller of this.#inFlight.values()) controller.abort();
		this.#inFlight.clear();
		for (const url of this.#ready.values()) URL.revokeObjectURL(url);
		this.#ready.clear();
		this.#fetchedFrom.clear();
		this.#missing.clear();
	}
}
