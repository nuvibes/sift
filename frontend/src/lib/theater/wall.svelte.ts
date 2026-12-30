/* The wall: its shape, the controls that reach every cell, which cell has the focus, and the one
 * media session a page is given. A cell runs itself. */

import { api } from '$lib/api/client';
import { TheaterSession, type WallFacts } from './session';
/* WHY NOT FOLLOWED: the Theater screen re-reads on `settingChanges` by calling `open` again, since
   only it knows which wall is its own. */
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

/* The ordinary player's volume, which a cell opens at: one preference, not a second. */
const PLAYER_VOLUME_KEY = 'playback.volume';

export const AUDIBLE_MARK_MS = 4000;

export class Wall {
	/** A shape rather than a layout's name: custom and healed shapes match no layout. */
	shape = $state<Shape>(OPENING);

	/** Every cell ever needed, kept past a layout change so sources survive shrinking. */
	readonly all: Cell[] = Array.from({ length: MOST_CELLS }, () => new Cell());

	constructor() {
		for (const cell of this.all) cell.elsewhere = () => this.#heldElsewhere(cell);
	}

	/** What the other drawn cells show or have next, so nothing is on screen twice. */
	#heldElsewhere(asking: Cell): Set<string> {
		const held = new Set<string>();
		for (const cell of this.cells) {
			if (cell === asking) continue;
			if (cell.holds !== null) held.add(cell.holds);
			if (cell.nextUp !== null) held.add(cell.nextUp);
		}
		return held;
	}

	/** Silence everything, without forgetting what each cell was set to on its own. */
	masterMuted = $state(true);
	paused = $state(true);
	focused = $state(0);

	/** Every cell addressed together (the backtick), so every verb reaches the whole wall. */
	everyCell = $state(false);

	/** A counter the wall flashes on, so a second press of the same key flashes again. */
	chosenTimes = $state(0);

	/** The cell pointed at from the bar, so its rectangle gets the aimed-at wash. */
	aiming = $state<number | 'every' | null>(null);

	aimedAt(index: number): boolean {
		return this.aiming === 'every' || this.aiming === index;
	}
	/* The `:focus-visible` question asked by hand, since the keys are bound on the window. */
	keyed = $state(false);
	autoplay = $state(false);

	/** Still choosing what to put in its cells, so a cell does not say what it waits for. */
	opening = $state(false);

	/* Whether an empty cell is filled at random on its own. Off on a wall opened with nothing
	   chosen, so the person says how it starts (`waiting`); on once they draw at random. */
	#draws = $state(true);
	/* Something was put on the wall before it opened, so arriving keeps it. */
	#chosen = false;
	#handedFirst = false;

	/** Opened on nothing and not started yet: the wall offers its starts instead of cells. */
	get waiting(): boolean {
		return !this.opening && this.#unstarted;
	}

	get #unstarted(): boolean {
		return !this.#draws && this.cells.every((cell) => cell.state === 'empty');
	}

	/** The first start: one file each out of the whole library, as an arrival with autoplay draws. */
	async drawAtRandom(): Promise<void> {
		this.#start(true);
		this.opening = true;
		try {
			await this.#openSomewhere();
		} finally {
			this.opening = false;
		}
	}

	/** Files or Loops handed over in order: cell k plays the k-th, then every C-th after it, C the cells. */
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

	/* Every start is a press, so the wall plays; the sound stays as it was. */
	#start(draws: boolean): void {
		this.#chosen = true;
		this.#draws = draws;
		this.paused = false;
		this.all.forEach((cell) => (cell.paused = false));
	}

	/** Every cell drawn: one for each place of the shape, and nothing beside it. */
	get cells(): Cell[] {
		return this.all.slice(0, this.shape.slots.length);
	}

	/** The cell a number means: a position in `cells`. */
	at(position: number): Cell | undefined {
		return this.cells[position];
	}

	get layout(): LayoutId | null {
		return named(this.shape);
	}

	/** The cell the sound last moved to, or null while everything is silent. */
	audible = $state<number | null>(null);

	soundMovedAt = $state(0);

	/** Silence everything, or let it back; only from a press, or the browser pauses it. */
	toggleMaster(): void {
		this.masterMuted = !this.masterMuted;
		// Letting it back unmutes every cell, since each starts muted; silencing writes nothing.
		if (!this.masterMuted) {
			this.audible ??= this.focused;
			this.all.forEach((cell) => (cell.muted = false));
		}
		this.#soundMoved();
	}

	/** Stop or start everything; starting clears each cell's own hold, stopping keeps them. */
	togglePause(): void {
		this.paused = !this.paused;
		if (!this.paused) this.all.forEach((cell) => (cell.paused = false));
	}

	/** Unmute one cell and silence the rest. Must be called from the press itself. */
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

	/** Mute or unmute several cells to one answer, from the press itself. */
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
		// Silencing hands the sound to whatever is left unmuted.
		this.audible = muted ? this.#stillAudible(last) : last;
		this.#soundMoved();
	}

	/** Which cells an unmute lets back; on a silenced wall the others are muted first. */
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

	/** Bring a cell forward with the sound, from a press, which allows the unmute. */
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

	/** Choose a cell by its number; the flash ties a digit, which points at nothing, to it. */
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

	/** The cells a control acts on: the chosen one, or all of them. */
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

	/** The cell really heard: unlike `audible`, null under a master mute, for the lock screen. */
	get heard(): number | null {
		return this.audible !== null && this.isAudible(this.audible) ? this.audible : null;
	}

	#stillAudible(besides: number): number | null {
		// Over what is drawn, and by position: a cell nobody can see is not where the sound went.
		const found = this.cells.findIndex((cell, at) => at !== besides && !cell.muted);
		return found === -1 ? null : found;
	}

	#soundMoved(): void {
		this.soundMovedAt = Date.now();
	}

	/** Change shape; a cell that falls off is released so it holds no run of ids. */
	setLayout(next: LayoutId): void {
		this.reshape(layoutNamed(next).shape);
	}

	/** The one door every shape change goes through, releasing what has no place. */
	reshape(next: Shape): void {
		this.#shaped = true;
		const wanted = next.slots.length;
		this.all.slice(wanted).forEach((cell) => cell.release());
		this.shape = next;
		if (this.focused >= wanted) this.focused = wanted - 1;
		if (this.audible !== null && this.audible >= wanted) this.audible = null;
		void this.#startMissing();
	}

	/** Another feed: the next shape up the ladder, or nothing at the top. */
	spawn(): void {
		const next = this.canGrow ? grown(this.shape) : null;
		if (next !== null) this.reshape(next);
	}

	/** Another feed like this one, just after it, on the same clip (`takeOver`); not at the top. */
	duplicate(index: number): void {
		const source = this.all[index];
		if (source === undefined || index >= this.shape.slots.length) return;

		const next = this.canGrow ? grown(this.shape) : null;
		if (next === null) return;

		/* The cells themselves move along, keeping each element; the spare goes beside. */
		const spare = this.all[next.slots.length - 1];
		this.all.splice(next.slots.length - 1, 1);
		this.all.splice(index + 1, 0, spare);
		// A handed cell's copy goes on through the same list, one ahead, rather than its filter.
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

	/** Take one feed off; the cells after it move up, so sources follow their pictures. */
	remove(index: number): void {
		const next = removeSlot(this.shape, index);
		if (next === this.shape) return;
		/* Moved, not copied, so no later cell restarts; the one taken off is released last. */
		const going = this.all[index];
		const last = this.shape.slots.length - 1;
		this.all.splice(index, 1);
		this.all.splice(last, 0, going);
		going.release();
		this.reshape(next);
	}

	/** Whether the wall can take another feed: up to the largest layout. */
	get canGrow(): boolean {
		return this.shape.slots.length < MOST_CELLS;
	}

	get canShrink(): boolean {
		return this.shape.slots.length > 1;
	}

	/* So `open` does not lay the stored layout over a shape built meanwhile. */
	#shaped = false;

	/* The wall outlives the screen: a second open re-reads preferences, not the arriving state. */
	#opened = false;

	resumes = false;

	get kept(): KeptWall {
		return {
			preset: this.preset,
			playing: this.cells.map((cell) => {
				const plays = cell.plays;
				if (plays === null) return null;
				const loop = plays.kind === 'loop' ? { loop: plays.loop.id } : {};
				// A video not loaded yet still holds its place in `resumeAt`.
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

	/** Take up a wall put away: the same shape, each cell on its file from where it reached. */
	resume(kept: KeptWall): void {
		this.#shaped = true;
		// A wall nobody had started is still the person's to start.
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
			// A wall read back from the tab's storage has only ids, so each cell asks for what it played.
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
		// Before the preferences round trip, so no cell says "nothing chosen yet" through it.
		this.opening = true;
		try {
			const values = await fetchSettingValues();
			const stored = values.get(LAYOUT_KEY);
			// Only if nobody built a shape meanwhile.
			if (typeof stored === 'string' && !this.#shaped) this.shape = layoutNamed(stored).shape;
			this.autoplay = values.get(AUTOPLAY_KEY) === true;
			this.resumes = values.get(RESUME_KEY) === true;

			/* The level goes to `$lib/player/loudness` before anything unmutes, never copied. */
			loudness.heard(values.get(PLAYER_VOLUME_KEY));
			const timer = Number(values.get(TIMER_KEY));
			if (Number.isFinite(timer) && timer > 0) {
				for (const cell of this.all) cell.timerSeconds = Math.round(timer);
			}
		} catch {
			// The wall opens on its shipped defaults.
		}
		// Muted either way: no browser grants sound to a page nobody has touched.
		if (arriving) {
			this.paused = this.#handedFirst ? false : !this.autoplay;
			// With nothing chosen and autoplay off, the person starts it (`waiting`).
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

	/** Begin a session, closing any before it; also when a page put away comes back. */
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

	/** The vault locked or unlocked: on a lock every drawn cell empties now, then refills. */
	vaultChanged(locked: boolean): void {
		if (this.waiting) return;
		for (const cell of this.cells) {
			// One left empty has nothing to hide, and is the person's to fill.
			if (cell.state === 'empty' && !this.#draws) continue;
			if (locked) cell.release('loading');
			void cell.restart();
		}
	}

	async #startMissing(): Promise<void> {
		if (!this.#draws) return;
		await Promise.all(this.cells.filter((cell) => cell.state === 'empty').map((c) => c.restart()));
	}

	/* Arriving from nothing, each empty cell opens on one page of a fresh shuffle per filter. */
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

	/** One file per cell, asked once per distinct filter; null in a slot means it fills itself. */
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

	/** Different files, the first rows of a fresh seeded shuffle; [] on failure. */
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

	/* This wall as a saved preset; a hand-built one is stored under `custom`. */
	get preset(): { layout: string; shape: StoredShape; cells: SavedCell[] } {
		return {
			layout: this.layout ?? 'custom',
			shape: writeShape(this.shape),
			cells: this.cells.map((cell) => cell.saved)
		};
	}

	/** Put a Saved Layout up: a start on a wall waiting for one; else the wall keeps its hold. */
	adopt(saved: { id?: string; layout: string; shape?: unknown; cells: SavedCell[] }): void {
		if (this.#unstarted) this.#start(true);
		this.#savedWall = saved.id ?? null;
		this.#chosen = true;
		this.#draws = true;
		this.all.forEach((cell) => cell.release());
		// The stored shape when it can be drawn, otherwise the layout an older wall was saved as.
		this.shape = readShape(saved.shape) ?? layoutNamed(saved.layout).shape;
		this.focused = 0;
		this.everyCell = false;
		this.audible = null;
		const wanted = this.cells;
		saved.cells.slice(0, wanted.length).forEach((one, at) => wanted[at].adopt(one));
	}
}

/** Report what a cell gave one file: no position, and a sitting sent in pieces is one view. */
/** A cell's start, on the sitting's first piece that carries it (`StartClock`). */
export type CellStart = Partial<Pick<components['schemas']['ViewReport'], 'started_ms' | 'cell'>>;

export async function countView(
	sitting: CellSitting,
	watchMs: number,
	session: string | null,
	inside: InsidePiece = {},
	start: CellStart = {}
): Promise<void> {
	const before = sitting.reported;
	/* Moved before the request, since the next piece may be sent first; put back on failure. */
	sitting.reported = (before ?? 0) + watchMs;
	try {
		await api.post(`/assets/${sitting.file}/view`, {
			// `ended` is false: a wall cuts things short by design.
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
		// A view that could not be counted is not worth interrupting a wall for.
		if (sitting.reported === (before ?? 0) + watchMs) sitting.reported = before;
	}
}

export const MEDIA_KIND_LABELS: Record<MediaKind, string> = {
	video_gif: 'Video and GIF',
	all: 'Everything'
};

/* The wall on screen, reachable from the bar the layout draws. */
class Showing {
	/** Outlives the screen so the corner panel can keep it running. */
	wall = $state<Wall | null>(null);

	#kept: KeptWall | null = null;

	/** What was last handed over (Open in Theater), in memory only: never in the address. */
	handed = $state<Handed[] | null>(null);

	/** Put these files or Loops on the wall now, or on the one the Theater opens next. */
	hand(handed: readonly Handed[]): void {
		this.handed = handed.slice(0, MOST_HANDED);
		const wall = this.ensure();
		wall.playList(this.handed);
	}

	/** The wall, made if missing or taken up again from memory or the tab's storage. */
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

	/** Let the wall go, unless the screen or the panel still draws it. */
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

	/* The page going away ends the session; one back from the back-forward cache begins one. */
	#listen(): void {
		if (this.#listening || typeof window === 'undefined') return;
		this.#listening = true;
		window.addEventListener('pagehide', () => {
			// A reload never runs the screen's teardown, so the wall is written down here.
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
