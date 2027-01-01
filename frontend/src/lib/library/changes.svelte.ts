import { tick, untrack } from 'svelte';
import type { components } from '$lib/api/schema';
import { toldOfAChange } from '$lib/api/told';
import { wroteJustNow } from '$lib/api/writes';
import { imports } from '$lib/library/imports.svelte';
import { durationToken, easingToken, measure, motion } from '$lib/shell/motion.svelte';

let feedRinging = false;

export function asTheFeed(ring: () => void): void {
	feedRinging = true;
	try {
		ring();
	} finally {
		feedRinging = false;
	}
}

const ECHO_MS = 1000;

function ownRing(): boolean {
	return !feedRinging || wroteJustNow(ECHO_MS);
}

export const RE_ASKED_EVERY_MS = 10_000;

export const TAKEN_EVERY_MS = 1000;

const HELD_MOST_MS = 120_000;

export class WalkingPace {
	#read: (taken: boolean) => unknown;
	#every: number;
	#last = Number.NEGATIVE_INFINITY;
	#tookAt = Number.NEGATIVE_INFINITY;
	#out = 0;
	#owed = false;
	#takenOut = 0;
	#takenOwed = false;
	#timer: ReturnType<typeof setTimeout> | null = null;
	#stopped = false;

	constructor(read: (taken: boolean) => unknown, every = RE_ASKED_EVERY_MS) {
		this.#read = read;
		this.#every = every;
	}

	bell(): void {
		if (this.#timer !== null || this.#stopped) return;
		if (this.#out > 0) {
			this.#owed = true;
			return;
		}
		const wait = this.#last + this.#every - Date.now();
		if (wait <= 0) return this.now();
		this.#timer = setTimeout(() => {
			this.#timer = null;
			this.bell();
		}, wait);
	}

	taken(): void {
		if (this.#stopped) return;
		if (this.#takenOut > 0) {
			this.#takenOwed = true;
			return;
		}
		const wait = this.#tookAt + TAKEN_EVERY_MS - Date.now();
		if (wait <= 0) {
			this.#tookAt = Date.now();
			return this.now(true);
		}
		this.#clear();
		this.#timer = setTimeout(() => {
			this.#timer = null;
			this.taken();
		}, wait);
	}

	now(taken = false): void {
		this.#clear();
		this.#owed = false;
		this.#last = Date.now();
		const asked = this.#read(taken);
		if (!(asked instanceof Promise)) return;
		this.#out += 1;
		if (taken) this.#takenOut += 1;
		let waiting = true;
		const over = () => {
			if (!waiting) return;
			waiting = false;
			clearTimeout(limit);
			this.#landed(taken);
		};
		const limit = setTimeout(over, HELD_MOST_MS);
		void asked.catch(() => undefined).finally(over);
	}

	#landed(taken: boolean): void {
		this.#out -= 1;
		this.#last = Date.now();
		if (taken) this.#takenOut -= 1;
		if (this.#takenOwed && this.#takenOut === 0) {
			this.#takenOwed = false;
			this.taken();
		}
		if (this.#owed && this.#out === 0) {
			this.#owed = false;
			this.bell();
		}
	}

	stop(): void {
		this.#stopped = true;
		this.#clear();
	}

	#clear(): void {
		if (this.#timer !== null) clearTimeout(this.#timer);
		this.#timer = null;
	}
}

export class OwnChanges {
	#count = 0;

	async change<T>(write: () => Promise<T>): Promise<T> {
		this.#count += 1;
		try {
			return await write();
		} finally {
			this.#count += 1;
		}
	}

	mark(): number {
		return this.#count;
	}

	since(mark: number): boolean {
		return mark === this.#count;
	}
}

type Follower = (() => void) | WalkingPace;

type Ring = 'own' | 'taken' | 'feed';

function follow(follower: Follower, ring: Ring): void {
	if (typeof follower === 'function') follower();
	else if (ring === 'own') follower.now();
	else if (ring === 'taken') follower.taken();
	else follower.bell();
}

class Signal {
	generation = $state(0);

	own = 0;

	takings = 0;

	#lasting = new Set<Follower>();

	changed(): void {
		toldOfAChange();
		this.generation += 1;
		const own = ownRing();
		if (own) this.own += 1;
		for (const listen of this.#lasting) follow(listen, own ? 'own' : 'feed');
	}

	taken(): void {
		toldOfAChange();
		this.generation += 1;
		this.takings += 1;
		for (const listen of this.#lasting) follow(listen, 'taken');
	}

	subscribe(listen: Follower): void {
		this.#lasting.add(listen);
	}
}

export function whenChanged(signal: Signal, reload: Follower): void {
	let seen = untrack(() => signal.generation);
	let own = signal.own;
	let takings = signal.takings;
	$effect(() => {
		const now = signal.generation;
		if (now === seen) return;
		seen = now;
		const ring = signal.takings !== takings ? 'taken' : signal.own !== own ? 'own' : 'feed';
		own = signal.own;
		takings = signal.takings;
		untrack(() => follow(reload, ring));
	});
	if (reload instanceof WalkingPace) $effect(() => () => reload.stop());
}

export const libraryChanges = new Signal();

export const arrivals = new Signal();

export const jobChanges = new Signal();

export const jobEnds = new Signal();

export const downloadChanges = new Signal();

export const settingChanges = new Signal();

export const mine = new Signal();

export const screenChanges = new Signal();

export const messageChanges = new Signal();

export const sameMusicChanges = new Signal();

export function reloadOnLibraryChange(reload: (taken: boolean) => unknown): void {
	const pace = new WalkingPace(reload);
	whenChanged(libraryChanges, pace);
	whenChanged(mine, pace);
	reloadOnFilesSettled(pace);
}

export function reloadOnFilesSettled(reload: Follower): void {
	let seen = untrack(() => imports.settled);
	$effect(() => {
		const now = imports.settled;
		if (now === seen) return;
		seen = now;
		if (untrack(() => imports.busy) === 0) untrack(() => follow(reload, 'feed'));
	});
}

export type AssetOpinion = components['schemas']['AssetOpinion'];

export type OpinionPatch = Pick<AssetOpinion, 'favorite' | 'rating'> &
	Partial<Pick<AssetOpinion, 'views' | 'pinned'>>;

type AssetState = AssetOpinion;

class AssetStateChanges {
	generation = $state(0);
	last: AssetState | null = null;

	changed(state: AssetState): void {
		this.last = state;
		this.generation += 1;
	}
}

export const assetState = new AssetStateChanges();

export function onAssetStateChange(apply: (state: AssetState) => void): void {
	let seen = untrack(() => assetState.generation);
	$effect(() => {
		const now = assetState.generation;
		if (now === seen) return;
		seen = now;
		const state = assetState.last;
		if (state) untrack(() => apply(state));
	});
}

class FilesGone {
	generation = $state(0);
	last: readonly string[] = [];

	left(ids: readonly string[]): void {
		this.last = ids;
		this.generation += 1;
	}
}

export const filesGone = new FilesGone();

class FilesLeaving {
	#held = new Map<string, number>();

	get size(): number {
		return this.#held.size;
	}

	has(id: string): boolean {
		return this.#held.has(id);
	}

	hold(ids: readonly string[]): void {
		for (const id of ids) this.#held.set(id, (this.#held.get(id) ?? 0) + 1);
	}

	release(ids: readonly string[]): void {
		for (const id of ids) {
			const count = (this.#held.get(id) ?? 0) - 1;
			if (count > 0) this.#held.set(id, count);
			else this.#held.delete(id);
		}
	}
}

export const filesLeaving = new FilesLeaving();

export function onFilesGone(apply: (ids: readonly string[]) => void): void {
	let seen = untrack(() => filesGone.generation);
	$effect(() => {
		const now = filesGone.generation;
		if (now === seen) return;
		seen = now;
		untrack(() => apply(filesGone.last));
	});
}

export const recorded = new Signal();

export const HISTORY_SETTLE_MS = 250;

export function rereadOnHistoryChange(reread: () => void, settle = HISTORY_SETTLE_MS): void {
	let pending: ReturnType<typeof setTimeout> | null = null;
	const soon = () => {
		if (pending !== null) clearTimeout(pending);
		pending = setTimeout(() => {
			pending = null;
			reread();
		}, settle);
	};
	whenChanged(recorded, soon);
	whenChanged(libraryChanges, new WalkingPace(soon));
	$effect(() => () => {
		if (pending !== null) clearTimeout(pending);
	});
}

function slideFrom(were: Map<Element, DOMRect>): void {
	if (motion.reduced) return;
	const duration = motion.duration(durationToken('--dur-fast', 140));
	const easing = `cubic-bezier(${easingToken('--ease', [0.2, 0, 0, 1]).join(', ')})`;
	for (const [row, was] of were) {
		if (!row.isConnected) continue;
		const now = row.getBoundingClientRect();
		const dx = was.left - now.left;
		const dy = was.top - now.top;
		if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
		row.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: 'none' }], {
			duration,
			easing
		});
	}
}

function scrollerOf(element: HTMLElement | null): HTMLElement | null {
	for (let at = element?.parentElement ?? null; at; at = at.parentElement) {
		const overflow = getComputedStyle(at).overflowY;
		if ((overflow === 'auto' || overflow === 'scroll') && at.scrollHeight > at.clientHeight)
			return at;
	}
	return null;
}

export class HeldNewcomers<T extends { id: string }> {
	shown: T[] = $state([]);
	waiting = 0;
	#latest: T[] = [];
	#wall: HTMLElement | null = null;

	take(items: T[], fromBell: boolean, joins = false): void {
		this.#latest = items;
		if (!fromBell || this.shown.length === 0) return this.letIn(!joins);
		const drawn = new Set(this.shown.map((row) => row.id));
		const fresh = items.filter((row) => !drawn.has(row.id)).length;
		if (fresh === 0 || this.#atTop()) return this.letIn();
		const answered = new Set(items.map((row) => row.id));
		const pushedOff: T[] = [];
		for (let at = this.shown.length - 1; at >= 0 && pushedOff.length < fresh; at--) {
			if (answered.has(this.shown[at].id)) break;
			pushedOff.unshift(this.shown[at]);
		}
		this.shown = [...items.filter((row) => drawn.has(row.id)), ...pushedOff];
		this.waiting = fresh;
	}

	letIn(slides = true): void {
		const were = this.#wall && slides ? measure(this.#wall.children) : null;
		this.shown = this.#latest;
		this.waiting = 0;
		if (were) void tick().then(() => slideFrom(were));
	}

	watch(wall: HTMLElement): () => void {
		this.#wall = wall;
		const scroller = scrollerOf(wall);
		const back = () => {
			if (this.waiting > 0 && this.#atTop()) this.letIn();
		};
		scroller?.addEventListener('scroll', back, { passive: true });
		return () => scroller?.removeEventListener('scroll', back);
	}

	#atTop(): boolean {
		const scroller = scrollerOf(this.#wall);
		const row = this.#wall?.firstElementChild as HTMLElement | null | undefined;
		return !scroller || scroller.scrollTop < (row?.offsetHeight ?? 0) / 2;
	}
}
