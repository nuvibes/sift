import { api } from '$lib/api/client';
import { TheaterSession, type WallFacts } from './session';
/* WHY NOT FOLLOWED: the Theater screen re-reads on `settingChanges` by calling `open` again, since only it knows which wall is its own. */
import { fetchSettingValues, onSettingsSaved } from '$lib/settings-ui/settings';
import { vault } from '$lib/shell/vault.svelte';
import { session as signedIn } from '$lib/shell/session.svelte';
import { storeWall, takeStoredWall, type KeptWall } from './kept';
import { dealt, MOST_HANDED } from './listed';
import type { Handed } from './plays';
import { loudness } from '$lib/player/loudness.svelte';
import type { InsidePiece } from '$lib/player/inside';
import type { CellSitting } from './cell-parts';
import { Cell, type MediaKind, type Ordering, type Playable, type SavedCell } from './cell.svelte';
import { PAGE_TIMEOUT_MS } from './filtered';
import { mintSeed, RANDOM } from '$lib/grid/sort-state.svelte';
import type { components } from '$lib/api/schema';
import {
	layout as layoutNamed,
	named,
	OPENING,
	readShape,
	writeShape,
	type StoredShape,
	remove as removeSlot,
	grown,
	MOST_CELLS,
	type LayoutId,
	type Shape
} from './layouts';

const LAYOUT_KEY = 'theater.layout';
const AUTOPLAY_KEY = 'theater.autoplay';
const TIMER_KEY = 'theater.timer_seconds';
const RESUME_KEY = 'theater.resume';

const PLAYER_VOLUME_KEY = 'playback.volume';

export const AUDIBLE_MARK_MS = 4000;

export class Wall {
	shape = $state<Shape>(OPENING);

	readonly all: Cell[] = Array.from({ length: MOST_CELLS }, () => new Cell());

	constructor() {
		for (const cell of this.all) cell.elsewhere = () => this.#heldElsewhere(cell);
	}

	#heldElsewhere(asking: Cell): Set<string> {
		const held = new Set<string>();
		for (const cell of this.cells) {
			if (cell === asking) continue;
			if (cell.holds !== null) held.add(cell.holds);
			if (cell.nextUp !== null) held.add(cell.nextUp);
		}
		return held;
	}

	masterMuted = $state(true);
	paused = $state(true);
	focused = $state(0);

	everyCell = $state(false);

	chosenTimes = $state(0);

	aiming = $state<number | 'every' | null>(null);

	aimedAt(index: number): boolean {
		return this.aiming === 'every' || this.aiming === index;
	}
	keyed = $state(false);
	autoplay = $state(false);

	opening = $state(false);

	#draws = $state(true);
	#chosen = false;
	#handedFirst = false;

	get waiting(): boolean {
		return !this.opening && this.#unstarted;
	}

	get #unstarted(): boolean {
		return !this.#draws && this.cells.every((cell) => cell.state === 'empty');
	}

	async drawAtRandom(): Promise<void> {
		this.#start(true);
		this.opening = true;
		try {
			await this.#openSomewhere();
		} finally {
			this.opening = false;
		}
	}

	playList(handed: readonly Handed[]): void {
		if (!this.#opened) this.#handedFirst = true;
		this.#start(false);
		const cells = this.cells;
		cells.forEach((cell, at) => {
			const mine = dealt(handed, at, cells.length);
			if (mine.length > 0) void cell.playList(mine);
			else cell.release();
		});
	}

	#start(draws: boolean): void {
		this.#chosen = true;
		this.#draws = draws;
		this.paused = false;
		this.all.forEach((cell) => (cell.paused = false));
	}

	get cells(): Cell[] {
		return this.all.slice(0, this.shape.slots.length);
	}

	at(position: number): Cell | undefined {
		return this.cells[position];
	}

	get layout(): LayoutId | null {
		return named(this.shape);
	}

	audible = $state<number | null>(null);

	soundMovedAt = $state(0);

	// quirk: A browser pauses a playing video that is unmuted outside a press
	toggleMaster(): void {
		this.masterMuted = !this.masterMuted;
		if (!this.masterMuted) {
			this.audible ??= this.focused;
			this.all.forEach((cell) => (cell.muted = false));
		}
		this.#soundMoved();
	}

	togglePause(): void {
		this.paused = !this.paused;
		if (!this.paused) this.all.forEach((cell) => (cell.paused = false));
	}

	solo(index: number): void {
		this.masterMuted = false;
		const heard = this.at(index);
		this.all.forEach((cell) => (cell.muted = cell !== heard));
		this.audible = index;
		this.#soundMoved();
	}

	toggleMute(index: number): void {
		const cell = this.at(index);
		if (cell === undefined) return;
		this.setMuted([index], !cell.muted);
	}

	setMuted(indexes: number[], muted: boolean): void {
		if (!muted) indexes = this.#lettingBack(indexes);
		let last: number | null = null;
		for (const index of indexes) {
			const cell = this.at(index);
			if (cell === undefined) continue;
			cell.muted = muted;
			last = index;
		}
		if (last === null) return;
		if (!muted) this.masterMuted = false;
		this.audible = muted ? this.#stillAudible(last) : last;
		this.#soundMoved();
	}

	#lettingBack(indexes: number[]): number[] {
		const named = indexes.filter((index) => this.at(index) !== undefined);
		if (named.length === 0) return named;
		if (this.masterMuted) {
			const kept = new Set(named.map((index) => this.at(index)));
			this.all.forEach((cell) => {
				if (!kept.has(cell)) cell.muted = true;
			});
		}
		return named;
	}

	promote(index: number): void {
		this.focused = index;
		this.everyCell = false;
		this.solo(index);
	}

	focus(index: number): void {
		if (index < 0 || index >= this.cells.length) return;
		this.focused = index;
		this.everyCell = false;
		this.keyed = true;
	}

	chooseByNumber(index: number): void {
		if (index < 0 || index >= this.cells.length) return;
		this.focus(index);
		this.chosenTimes += 1;
	}

	focusEvery(): void {
		this.everyCell = true;
		this.keyed = true;
		this.chosenTimes += 1;
	}

	get addressedAt(): number[] {
		if (this.everyCell) return this.cells.map((_, at) => at);
		const one = Math.min(this.focused, this.cells.length - 1);
		return one < 0 ? [] : [one];
	}

	get addressed(): Cell[] {
		return this.addressedAt.flatMap((at) => this.at(at) ?? []);
	}

	unkey(): void {
		this.keyed = false;
	}

	isAudible(index: number): boolean {
		return !this.masterMuted && this.at(index)?.muted === false;
	}

	get heard(): number | null {
		return this.audible !== null && this.isAudible(this.audible) ? this.audible : null;
	}

	#stillAudible(besides: number): number | null {
		const found = this.cells.findIndex((cell, at) => at !== besides && !cell.muted);
		return found === -1 ? null : found;
	}

	#soundMoved(): void {
		this.soundMovedAt = Date.now();
	}

	setLayout(next: LayoutId): void {
		this.reshape(layoutNamed(next).shape);
	}

	reshape(next: Shape): void {
		this.#shaped = true;
		const wanted = next.slots.length;
		this.all.slice(wanted).forEach((cell) => cell.release());
		this.shape = next;
		if (this.focused >= wanted) this.focused = wanted - 1;
		if (this.audible !== null && this.audible >= wanted) this.audible = null;
		void this.#startMissing();
	}

	spawn(): void {
		const next = this.canGrow ? grown(this.shape) : null;
		if (next !== null) this.reshape(next);
	}

	duplicate(index: number): void {
		const source = this.all[index];
		if (source === undefined || index >= this.shape.slots.length) return;

		const next = this.canGrow ? grown(this.shape) : null;
		if (next === null) return;

		const spare = this.all[next.slots.length - 1];
		this.all.splice(next.slots.length - 1, 1);
		this.all.splice(index + 1, 0, spare);
		const list = source.listAfter;
		void spare.takeOver(
			source.saved,
			list === null ? source.plays : null,
			0,
			list,
			source.kindPlayed
		);
		this.reshape(next);
	}

	remove(index: number): void {
		const next = removeSlot(this.shape, index);
		if (next === this.shape) return;
		const going = this.all[index];
		const last = this.shape.slots.length - 1;
		this.all.splice(index, 1);
		this.all.splice(last, 0, going);
		going.release();
		this.reshape(next);
	}

	get canGrow(): boolean {
		return this.shape.slots.length < MOST_CELLS;
	}

	get canShrink(): boolean {
		return this.shape.slots.length > 1;
	}

	#shaped = false;

	#opened = false;

	resumes = false;

	get kept(): KeptWall {
		return {
			preset: this.preset,
			playing: this.cells.map((cell) => {
				const plays = cell.plays;
				if (plays === null) return null;
				const loop = plays.kind === 'loop' ? { loop: plays.loop.id } : {};
				const at = cell.position > 0 ? cell.position : (cell.resumeAt ?? 0);
				return { id: plays.file.id, ...loop, plays, at, seed: cell.seed };
			}),
			runs: this.cells.map((cell) => ({
				empty: cell.state === 'empty',
				list: cell.listAfter,
				kind: cell.kindPlayed
			})),
			draws: this.#draws,
			focused: this.focused,
			vaultOpen: vault.unlocked
		};
	}

	resume(kept: KeptWall): void {
		this.#shaped = true;
		this.#chosen = kept.draws || kept.runs.some((run) => !run.empty);
		this.#draws = kept.draws;
		this.shape = readShape(kept.preset.shape) ?? layoutNamed(kept.preset.layout).shape;
		const wanted = this.cells;
		this.focused = Math.min(Math.max(kept.focused, 0), wanted.length - 1);
		kept.preset.cells.slice(0, wanted.length).forEach((saved, at) => {
			const was = kept.playing[at] ?? null;
			const run = kept.runs[at];
			const cell = wanted[at];
			if (run?.empty && !kept.draws) {
				cell.takeEmpty(saved);
				return;
			}
			const list = run?.list ?? null;
			if (was !== null && was.plays === undefined) {
				const kept: Handed = was.loop
					? { kind: 'loop', id: was.loop }
					: { kind: 'file', id: was.id };
				void cell.resumeOn(saved, kept, was.at, list, run?.kind);
			} else void cell.takeOver(saved, was?.plays ?? null, was?.at ?? 0, list, run?.kind);
			if (was !== null && was.seed !== null && cell.sort === RANDOM) cell.seed = was.seed;
		});
	}

	async open(): Promise<void> {
		const arriving = !this.#opened;
		this.#opened = true;
		this.opening = true;
		try {
			const values = await fetchSettingValues();
			const stored = values.get(LAYOUT_KEY);
			if (typeof stored === 'string' && !this.#shaped) this.shape = layoutNamed(stored).shape;
			this.autoplay = values.get(AUTOPLAY_KEY) === true;
			this.resumes = values.get(RESUME_KEY) === true;

			loudness.heard(values.get(PLAYER_VOLUME_KEY));
			const timer = Number(values.get(TIMER_KEY));
			if (Number.isFinite(timer) && timer > 0) {
				for (const cell of this.all) cell.timerSeconds = Math.round(timer);
			}
		} catch {}
		if (arriving) {
			this.paused = this.#handedFirst ? false : !this.autoplay;
			if (!this.#chosen) this.#draws = this.autoplay;
		}
		try {
			await (arriving && this.#draws ? this.#openSomewhere() : this.#startMissing());
		} finally {
			this.opening = false;
		}
	}

	session: TheaterSession | null = null;
	#savedWall: string | null = null;

	get facts(): WallFacts {
		return {
			layout: this.layout ?? 'custom',
			cells: this.cells.length,
			arrangement: this.#savedWall,
			sources: this.cells.map((cell) => cell.saved.source)
		};
	}

	beginSession(): void {
		this.endSession();
		this.session = new TheaterSession();
		this.session.open();
	}

	endSession(): void {
		this.session?.close(this.facts);
		this.session = null;
	}

	close(): void {
		this.all.forEach((cell) => cell.release());
		this.audible = null;
	}

	vaultChanged(locked: boolean): void {
		if (this.waiting) return;
		for (const cell of this.cells) {
			if (cell.state === 'empty' && !this.#draws) continue;
			if (locked) cell.release('loading');
			void cell.restart();
		}
	}

	async #startMissing(): Promise<void> {
		if (!this.#draws) return;
		await Promise.all(this.cells.filter((cell) => cell.state === 'empty').map((c) => c.restart()));
	}

	async #openSomewhere(): Promise<void> {
		const waiting = this.cells.filter((cell) => cell.state === 'empty');
		const drawn = await this.#drawOneEach(waiting);
		await Promise.all(
			waiting.map((cell, at) => {
				const file = drawn[at];
				return file === null ? cell.restart() : cell.startOn(file);
			})
		);
	}

	async #drawOneEach(cells: readonly Cell[]): Promise<(Playable | null)[]> {
		const out: (Playable | null)[] = cells.map(() => null);
		const groups = new Map<string, number[]>();
		cells.forEach((cell, at) => {
			const narrowing = cell.drawQuery;
			if (narrowing === null) return;
			const key = JSON.stringify(Object.entries(narrowing).sort());
			const already = groups.get(key);
			if (already) already.push(at);
			else groups.set(key, [at]);
		});
		await Promise.all(
			[...groups.values()].map(async (places) => {
				const narrowing = cells[places[0]].drawQuery;
				if (narrowing === null) return;
				const files = await this.#someAtRandom(narrowing, places.length);
				places.forEach((at, nth) => (out[at] = files[nth] ?? null));
			})
		);
		return out;
	}

	async #someAtRandom(narrowing: Record<string, string>, count: number): Promise<Playable[]> {
		try {
			const page = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
				query: {
					...narrowing,
					sort: RANDOM,
					seed: String(mintSeed()),
					limit: String(count),
					counted: 'false'
				},
				signal: AbortSignal.timeout(PAGE_TIMEOUT_MS)
			});
			return page.items;
		} catch {
			return [];
		}
	}

	get preset(): { layout: string; shape: StoredShape; cells: SavedCell[] } {
		return {
			layout: this.layout ?? 'custom',
			shape: writeShape(this.shape),
			cells: this.cells.map((cell) => cell.saved)
		};
	}

	adopt(saved: { id?: string; layout: string; shape?: unknown; cells: SavedCell[] }): void {
		if (this.#unstarted) this.#start(true);
		this.#savedWall = saved.id ?? null;
		this.#chosen = true;
		this.#draws = true;
		this.all.forEach((cell) => cell.release());
		this.shape = readShape(saved.shape) ?? layoutNamed(saved.layout).shape;
		this.focused = 0;
		this.everyCell = false;
		this.audible = null;
		const wanted = this.cells;
		saved.cells.slice(0, wanted.length).forEach((one, at) => wanted[at].adopt(one));
	}
}

export type CellStart = Partial<Pick<components['schemas']['ViewReport'], 'started_ms' | 'cell'>>;

export async function countView(
	sitting: CellSitting,
	watchMs: number,
	session: string | null,
	inside: InsidePiece = {},
	start: CellStart = {}
): Promise<void> {
	const before = sitting.reported;
	sitting.reported = (before ?? 0) + watchMs;
	try {
		await api.post(`/assets/${sitting.file}/view`, {
			body: {
				watch_ms: watchMs,
				already_reported_ms: before,
				position_ms: null,
				ended: false,
				sitting: sitting.id,
				screen: 'theater',
				theater_session: session,
				...inside,
				...start
			},
			keepalive: true
		});
	} catch {
		if (sitting.reported === (before ?? 0) + watchMs) sitting.reported = before;
	}
}

export const MEDIA_KIND_LABELS: Record<MediaKind, string> = {
	video_gif: 'Video and GIF',
	all: 'Everything'
};

class Showing {
	wall = $state<Wall | null>(null);

	#kept: KeptWall | null = null;

	handed = $state<Handed[] | null>(null);

	hand(handed: readonly Handed[]): void {
		this.handed = handed.slice(0, MOST_HANDED);
		const wall = this.ensure();
		wall.playList(this.handed);
	}

	ensure(): Wall {
		if (this.wall === null) {
			this.wall = new Wall();
			const account = signedIn.viewer?.id ?? null;
			const stored = account === null ? null : takeStoredWall(account);
			const kept = this.#kept ?? stored;
			this.#kept = null;
			if (kept !== null && (vault.unlocked || !kept.vaultOpen)) this.wall.resume(kept);
			this.wall.beginSession();
			this.#listen();
		}
		return this.wall;
	}

	drop(stillDrawn: boolean): void {
		if (stillDrawn || this.wall === null) return;
		this.#kept = this.wall.resumes ? this.wall.kept : null;
		this.#store(this.#kept);
		this.wall.endSession();
		this.wall.close();
		this.wall = null;
	}

	resumeChanged(on: boolean): void {
		if (this.wall !== null) this.wall.resumes = on;
		if (on) return;
		this.#kept = null;
		this.#store(null);
	}

	#store(kept: KeptWall | null): void {
		const account = signedIn.viewer?.id;
		if (account) storeWall(account, kept);
	}

	#listening = false;

	#listen(): void {
		if (this.#listening || typeof window === 'undefined') return;
		this.#listening = true;
		window.addEventListener('pagehide', () => {
			if (this.wall?.resumes) this.#store(this.wall.kept);
			this.wall?.endSession();
		});
		window.addEventListener('pageshow', (event) => {
			if (event.persisted) this.wall?.beginSession();
		});
	}
}

export const showing = new Showing();

onSettingsSaved((saved) => {
	if (RESUME_KEY in saved) showing.resumeChanged(saved[RESUME_KEY] === true);
});
