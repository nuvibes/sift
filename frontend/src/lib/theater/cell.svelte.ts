/* One cell of the wall: handed a query, not a file, it keeps finding itself something to play.
 * Repeating is decided here on `ended`, since only the cell knows what "again" means. */

import { api, ApiError } from '$lib/api/client';
import { Loop } from '$lib/player/loop.svelte';
import { loudness } from '$lib/player/loudness.svelte';
import { planFor, type PlaybackPlan, type Quality } from '$lib/player/playback';
import { capabilitiesWithout, played, refused } from '$lib/player/capabilities';
import type { FileFacts } from '$lib/player/facts';
import { isLoopMode, type LoopMode } from '$lib/player/loop-modes';

const SIMILARITY = 'similarity';

export const PLAN_UNASKED = "Sift couldn't start this file. Press Next to play another file.";
import { savedQuery } from '$lib/search/search.svelte';
import { newSittingId } from '$lib/player/sitting.svelte';
import { mintSeed, RANDOM } from '$lib/grid/sort-state.svelte';
import { DEFAULT_ASPECT, isAspect, ratioOf, type AspectId } from './aspects';
import { anotherRound, showingOrder } from './orders';
import type { SpriteSheet } from '$lib/player/trickplay';
import { filteredPage, type CellPage } from './filtered';
import { listAfter, listedPage, shuffled } from './listed';
import { asFile, carried, keptPlays, keyOf, titleOf } from './plays';
import type { CarriedLoop, Handed, Plays } from './plays';
import type { components } from '$lib/api/schema';

/* LIVE: followed by routes/theater/+page.svelte (the wall opened again on the settings bell) */

/** One file as a cell knows it: the grid's tile; the scrub strip is fetched on screen. */
export type Playable = Pick<
	components['schemas']['AssetSummary'],
	| 'id'
	| 'media_type'
	| 'duration_ms'
	| 'thumb'
	| 'art'
	| 'original_filename'
	| 'width'
	| 'height'
	/* What a verb reads to word itself; `concealed` because Save reads it. */
	| 'favorite'
	| 'rating'
	| 'concealed'
>;

/** A cell as written down, never what it was playing, in the wire's read-side spelling. */
export type SavedCell = components['schemas']['CellBody-Output'];

/** One cell's sitting with one file, with how much the server has been told so far. */
export interface CellSitting {
	readonly file: string;
	readonly id: string;
	reported: number | null;
	/** How long the file took to start here, until its first piece carries it (`StartClock`). */
	started: number | null;
	startSent: boolean;
}

export const MEDIA_KINDS = ['video_gif', 'all'] as const;
export type MediaKind = (typeof MEDIA_KINDS)[number];

export type Ordering = 'in_order' | 'shuffle';

const NOTHING_ELSEWHERE: ReadonlySet<string> = new Set();

/* The server keeps these as free text; a guard narrows them so the fallback type-checks. */
function isMediaKind(value: string): value is MediaKind {
	return (MEDIA_KINDS as readonly string[]).includes(value);
}

/** Refill once the run has this few left, so a cell never waits on a request to move on. */
const REFILL_AT = 8;

const HISTORY = 40;

/** Files asked about before a converted one is taken: the install has one converter. */
const DIRECT_TRIES = 4;

const GIVE_UP_AFTER = 3;

type CellState = 'empty' | 'loading' | 'ready' | 'waiting' | 'stopped' | 'nothing_here' | 'failed';

type Choice = { plays: Plays; plan: PlaybackPlan };

let counter = 0;

export interface CellPicture {
	video: HTMLVideoElement | null;
	still: HTMLImageElement | HTMLCanvasElement | null;
	stage: HTMLElement | null;
}

export class Cell {
	/** Stable for the life of the wall, so a cell keeps its identity across a layout change. */
	readonly key = `cell-${++counter}`;

	source = $state('');
	mediaKind = $state<MediaKind>('video_gif');

	/** The drawer's word for the Random order, read off `sort` so the two never disagree. */
	get ordering(): Ordering {
		return this.sort === RANDOM ? 'shuffle' : 'in_order';
	}

	/** What is on screen or next in the wall's other cells (`holds`), stepped over while others can play. */
	elsewhere: () => ReadonlySet<string> = () => NOTHING_ELSEWHERE;

	get nextUp(): string | null {
		return this.#ahead === null ? null : keyOf(this.#ahead.plays);
	}
	/** The shape this cell is held to; on the cell, so it survives a rearranged wall. */
	aspect = $state<AspectId>(DEFAULT_ASPECT);
	endBehaviour = $state<LoopMode>('loop_all');
	timerSeconds = $state<number | null>(null);

	/** The application's one level (`$lib/player/loudness`); a cell owns only `muted`. */
	get volume(): number {
		return loudness.level;
	}

	set volume(level: number) {
		loudness.set(level);
	}

	/** Every cell starts muted: no browser begins several videos with sound unasked. */
	muted = $state(true);

	/* Kept here because both bars draw them; `seek` is installed by the view while mounted. */
	position = $state(0);

	/** Where the next file should start, so a wall taken up again does not restart it. */
	resumeAt = $state<number | null>(null);
	problem = $state<string | null>(null);
	duration = $state(0);
	/** Sift's, as the element is rebuilt per file. Not saved: a rate is a key held down. */
	rate = $state(1);
	seek: ((seconds: number) => void) | null = $state(null);
	/** Start this file again for `loop_one`: an ended element is paused, so a seek alone stalls. */
	replay: (() => void) | null = $state(null);
	shot: (() => CellPicture) | null = $state(null);
	/** Installed by the view, which can swap the stream and carry the playhead across. */
	changeQuality: ((quality: Quality) => void) | null = $state(null);
	quality = $state<Quality | null>(null);

	/* On the cell because the bar and the panel over the picture must read one answer. */
	factsOpen = $state(false);
	timing = $state(false);
	qualityOpen = $state(false);

	/** This one cell held, apart from the wall's hold: either saying stop is enough. */
	paused = $state(false);

	state = $state<CellState>('empty');

	/** What this cell was started on: a file, or a Loop of one. */
	#started = $state<Plays | null>(null);

	/** The file on screen, whatever carries it: the one reading of it. */
	get playing(): Playable | null {
		return this.#started?.file ?? null;
	}

	set playing(file: Playable | null) {
		this.#put(file === null ? null : asFile(file));
	}

	/* A Loop's ends go with it: only marks a person set outlive what was on screen. */
	#put(next: Plays | null): void {
		if (this.plays?.kind === 'loop' && next?.kind !== 'loop') this.loop.clear();
		this.#started = next;
	}

	/** What plays here now: a Loop only while its stretch is the one running (`carried`). */
	get plays(): Plays | null {
		return carried(this.#started, this.loop);
	}

	/** What this cell holds, as the wall tells cells apart (`keyOf`). */
	get holds(): string | null {
		return this.#started === null ? null : keyOf(this.#started);
	}

	/** What the cell says it plays: a Loop's name, else the file's. */
	get title(): string | null {
		const now = this.plays;
		return now === null ? null : titleOf(now);
	}

	plan = $state<PlaybackPlan | null>(null);

	/** Whether this file's sound is being repaired: `pending`, `repaired`, `off`, or null. */
	repair = $state<string | null>(null);
	sheet = $state<SpriteSheet | null>(null);
	facts = $state<FileFacts | null>(null);

	/** One A-B loop per cell: two cells may hold the same file. */
	readonly loop = new Loop();

	#queue: Plays[] = [];
	#history: Plays[] = [];
	#historyLength = $state(0);
	/** The next file and its plan, found while this one plays; keyed by era. */
	#ahead: { era: number; plays: Plays; plan: PlaybackPlan } | null = null;
	#looking: { era: number; done: Promise<void> } | null = null;
	/** An era, since a stale flag would stop the next source's fill. */
	#filling: number | null = null;
	#sitting: CellSitting | null = null;
	/** Bumped when the source changes or the cell empties, so a stale answer cannot attach. */
	#era = 0;
	#offset = 0;
	/** The last file filled; a seekable order continues after it, so no file repeats. */
	#last: string | null = null;
	#more = true;
	/** The round's order where one page held the whole source, so the next round differs. */
	#round: string[] | null = null;
	/** Files of a one-page round stepped over, so the next round is judged on what was shown. */
	#passed = new Set<string>();
	/** Whether each file of a one-page round played direct, for `showingOrder`. */
	#direct = new Map<string, boolean>();
	#shownRound: string[] = [];

	/** Failures in a row: a wall is unattended, so a few are stepped over before it stops. */
	#failures = 0;

	/** The file already asked for again as a conversion, so a second refusal is a failure. */
	#fellBack: string | null = null;
	/** The file the element last started, which proves its codec once the facts say which. */
	#startedOn: string | null = null;

	/* Files or Loops handed over in order (`Wall.playList`), played instead of the filter until one is set. */
	#list = $state.raw<Handed[] | null>(null);

	/* What of that list plays: all of it, whatever the cell's filter draws, until a person chooses. */
	#listKind = $state<MediaKind>('all');

	/** The kinds playing here now, which the Media type controls show and `playOnly` changes. */
	get kindPlayed(): MediaKind {
		return this.#list === null ? this.mediaKind : this.#listKind;
	}

	/** A Media type chosen for this cell, for its filter and for what it was handed. */
	playOnly(kind: MediaKind): void {
		this.mediaKind = this.#listKind = kind;
		void this.restart();
	}

	/** Whether this cell plays what was handed to it rather than its filter. */
	get listed(): boolean {
		return this.#list !== null;
	}

	/** Play these in their order; the cell's end rule says what happens after the last. */
	async playList(handed: readonly Handed[]): Promise<void> {
		this.#pending = null;
		this.#list = [...handed];
		this.#listKind = 'all';
		this.orderBy(null);
		await this.restart();
	}

	/** The handed list from the one after what is on screen, so a copy shows the next one. */
	get listAfter(): Handed[] | null {
		const list = this.#list;
		if (list === null) return null;
		return listAfter(list, this.#started);
	}

	/** The order this cell draws in; a fresh cell is Random with its own seed. */
	sort = $state<string | null>(RANDOM);

	/** Which shuffle while Random; not saved, so a wall put away is shuffled afresh. */
	seed = $state<number | null>(mintSeed());

	/** Put this cell in an order, minting a shuffle when it is one. The caller rebuilds the run. */
	orderBy(next: string | null): void {
		this.sort = next;
		this.seed = next === RANDOM ? mintSeed() : null;
	}

	get query(): Record<string, string> {
		const asked: Record<string, string> = {};
		if (this.source.trim()) asked.q = this.source.trim();
		if (this.sort) asked.sort = this.sort;
		// A seed only beside Random: the server ignores it under any other order.
		if (this.sort === RANDOM && this.seed !== null) asked.seed = String(this.seed);
		// The cell's own scope, apart from the filters a person chose in it.
		if (this.mediaKind === 'video_gif') asked.screen_media = 'video|gif';
		return asked;
	}

	/** What the wall asks the random route for, or null under any order but Random. */
	get drawQuery(): Record<string, string> | null {
		if (this.#list !== null) return null;
		if (this.sort !== null && this.sort !== RANDOM) return null;
		const narrowing = { ...this.query };
		delete narrowing.sort;
		delete narrowing.seed;
		return narrowing;
	}

	get hasBack(): boolean {
		return this.#historyLength > 1;
	}

	/** One file on screen in one cell is one view however often it repeats or is redrawn. */
	sittingWith(file: string): CellSitting {
		if (this.#sitting?.file !== file)
			this.#sitting = {
				file,
				id: newSittingId(),
				reported: null,
				started: null,
				startSent: false
			};
		return this.#sitting;
	}

	/** The size the player drew a file at, which beats the stored one. */
	measured = $state<{ file: string; width: number; height: number } | null>(null);

	/** Why nothing plays: no copy of what this cell looked for can be read now. */
	unreachable = $state(false);
	/** The server's sentence for a filter it refused whole, or null. */
	refusal = $state<string | null>(null);
	#missed: 'none' | 'unreached' | 'other' = 'none';

	posterSize = $state<{ file: string; width: number; height: number } | null>(null);

	coming = $state<Playable | null>(null);

	/** The shape every surface draws this cell at: chosen, measured, stored, then the poster's. */
	get shape(): number | null {
		const asked = ratioOf(this.aspect);
		if (asked !== null) return asked;
		const file = this.playing ?? this.coming;
		if (file === null) return null;
		const seen = this.measured?.file === file.id ? this.measured : null;
		if (file.width && file.height)
			return seen ? seen.width / seen.height : file.width / file.height;
		const poster = this.posterSize?.file === file.id ? this.posterSize : null;
		if (
			poster &&
			(!seen || Math.abs((seen.width / seen.height) * poster.height - poster.width) <= 2)
		)
			return poster.width / poster.height;
		return seen ? seen.width / seen.height : null;
	}

	measure(file: string, width: number, height: number): void {
		if (width > 0 && height > 0) this.measured = { file, width, height };
	}

	measurePoster(file: string, width: number, height: number): void {
		if (width > 0 && height > 0 && this.measured?.file !== file)
			this.posterSize = { file, width, height };
	}

	/* The filter in the bar's named spelling, which the facet columns tick from; believed only
	   while folding it gives back exactly `source`. */
	#written = $state('');

	/** A filter chosen while this cell played, waiting for the file to end. */
	#pending = $state<string | null>(null);

	get narrowingWaits(): boolean {
		return this.#pending !== null;
	}

	get narrowing(): URLSearchParams {
		if (this.#pending !== null) return new URLSearchParams(this.#pending);
		const held = new URLSearchParams(this.#written);
		const same = savedQuery(new URLSearchParams(this.#written).toString()) === this.source;
		const out = same ? held : new URLSearchParams(this.source ? { q: this.source } : {});
		/* The search mode travels with the filter: a smart search is a different set of files. */
		out.delete('sort');
		if (this.sort) out.set('sort', this.sort);
		return out;
	}

	/** Filter this cell to what the bar wrote: at the end of the file, or now if nothing plays or
	 * a Loop does, which has no end to wait for. */
	narrowTo(params: URLSearchParams, { playing = true }: { playing?: boolean } = {}): void {
		if (playing && !this.paused && this.playing !== null && this.plays?.kind !== 'loop') {
			this.#pending = params.toString();
			return;
		}
		this.#pending = null;
		void this.#narrow(params);
	}

	#narrow(params: URLSearchParams): Promise<void> {
		this.#list = null;
		this.#written = params.toString();
		this.source = savedQuery(this.#written);
		// Through `orderBy`, so Random gets a seed; a search by meaning goes with its filter.
		const asked = params.get('sort');
		this.orderBy(asked ?? (this.sort === SIMILARITY ? null : this.sort));
		return this.restart();
	}

	async #applyPending(): Promise<void> {
		const params = new URLSearchParams(this.#pending ?? '');
		this.#pending = null;
		await this.#narrow(params);
	}

	get saved(): SavedCell {
		return {
			source: this.source,
			media_kind: this.mediaKind,
			ordering: this.ordering,
			end_behaviour: this.endBehaviour,
			timer_seconds: this.timerSeconds,
			volume: this.volume,
			sort: this.sort,
			aspect: this.aspect
		};
	}

	/* Every stored word is checked, so a later version's wall cannot leave a cell inert. */
	adopt(saved: SavedCell): void {
		this.#take(saved);
		void this.restart();
	}

	/** Take over a cell's settings and leave it empty, for the person to choose. */
	takeEmpty(saved: SavedCell): void {
		this.#take(saved);
		this.release();
	}

	/**
	 * Take over another cell's source and what it plays, from `at`: a copy, or a wall taken up
	 * again. A cell handed a `list` goes on through it rather than its filter.
	 */
	async takeOver(
		saved: SavedCell,
		plays: Plays | null,
		at = 0,
		list: readonly Handed[] | null = null,
		listKind: MediaKind = 'all'
	): Promise<void> {
		this.#take(saved, list, listKind);
		if (plays === null) {
			await this.restart();
			return;
		}
		await this.#begin(plays, at);
	}

	/** Whether the source changed or the cell emptied since `era` was read: its answer is dropped. */
	#outdated(era: number): boolean {
		return era !== this.#era;
	}

	/** Open on one file and find the rest from the top. */
	async startOn(file: Playable, at = 0): Promise<void> {
		await this.#begin(asFile(file), at);
	}

	/* The era bump keeps old answers out. */
	async #begin(plays: Plays, at: number): Promise<void> {
		const { file } = plays;
		const era = ++this.#era;
		this.#forgetRun();
		this.problem = null;
		this.unreachable = false;
		this.state = 'loading';
		this.coming = file;
		let plan: PlaybackPlan | null;
		try {
			plan = await this.#planOr(file.id);
		} catch {
			// The ask failed, not the file: the pressed file stays, and a press asks again.
			if (this.#outdated(era)) return;
			this.problem = PLAN_UNASKED;
			this.state = 'failed';
			return;
		}
		if (this.#outdated(era)) return;
		if (plan === null) {
			await this.restart();
			return;
		}
		this.#history.push(plays);
		this.#historyLength = this.#history.length;
		this.resumeAt = at > 0 ? at : null;
		this.#show(plays, plan);
	}

	/**
	 * Take up a saved cell on a file or a Loop known by id, asked of the server so Hidden is obeyed;
	 * one that is gone leaves the cell to its list or its filter.
	 */
	async resumeOn(
		saved: SavedCell,
		kept: Handed,
		at = 0,
		list: readonly Handed[] | null = null,
		listKind: MediaKind = 'all'
	): Promise<void> {
		this.#take(saved, list, listKind);
		const era = ++this.#era;
		// Out of `empty` now, or the wall's opening draw fills this cell too (`Wall.open`).
		this.state = 'loading';
		const plays = await keptPlays(kept);
		if (this.#outdated(era)) return;
		await (plays === null ? this.restart() : this.#begin(plays, at));
	}

	#take(
		saved: SavedCell,
		list: readonly Handed[] | null = null,
		listKind: MediaKind = 'all'
	): void {
		this.#pending = null;
		this.#list = list === null ? null : [...list];
		this.#listKind = listKind;
		this.source = saved.source;
		this.mediaKind = isMediaKind(saved.media_kind) ? saved.media_kind : 'video_gif';
		this.endBehaviour = isLoopMode(saved.end_behaviour) ? saved.end_behaviour : 'loop_all';
		this.timerSeconds = saved.timer_seconds ?? null;
		/* The level is the account's, not the wall's. `sort` passes unchecked for a later version's
		   mode, through `orderBy` so Random gets a fresh shuffle. */
		this.orderBy(typeof saved.sort === 'string' && saved.sort ? saved.sort : null);
		this.aspect = isAspect(saved.aspect) ? saved.aspect : DEFAULT_ASPECT;
	}

	/** What was lined up, shown and stepped over, all from the top again. */
	#forgetRun(): void {
		this.#queue = [];
		this.#ahead = null;
		this.#history = [];
		this.#historyLength = 0;
		this.#missed = 'none';
		this.#passed.clear();
		this.#direct.clear();
		this.#shownRound = [];
		this.#offset = 0;
		this.#last = null;
		this.#more = true;
		this.#failures = 0;
	}

	/** Point the cell at something else and start from the top; a new run is a new draw. */
	async restart(avoiding: string | null = null): Promise<void> {
		const era = ++this.#era;
		this.#forgetRun();
		if (this.sort === RANDOM) this.seed = mintSeed();
		this.plan = null;
		this.playing = this.coming = null;
		this.sheet = null;
		this.facts = null;
		this.repair = null;
		this.state = 'loading';
		await this.#fill();
		if (this.#outdated(era)) return;
		this.#leaveOut(avoiding);
		await this.advance();
	}

	/** Somewhere else out of this cell's source, never what is on screen: the casino control. */
	async somethingElse(): Promise<void> {
		if (this.#list !== null) this.#list = shuffled(this.#list);
		await this.restart(this.holds);
	}

	#leaveOut(key: string | null): void {
		if (key === null) return;
		const rest = this.#queue.filter((one) => keyOf(one) !== key);
		if (rest.length > 0 || this.#more) this.#queue = rest;
	}

	/** Change what comes next without changing what is on screen. */
	async reorder(): Promise<void> {
		this.#era += 1;
		this.#queue = [];
		this.#ahead = null;
		this.#offset = 0;
		this.#last = null;
		this.#more = true;
		await this.#fill();
	}

	/** Let go and stop; the run goes too, since its ids may be out of this account's reach now. */
	release(state: CellState = 'empty'): void {
		this.#era += 1;
		this.#queue = [];
		this.#ahead = null;
		this.#pending = null;
		this.#history = [];
		this.#historyLength = 0;
		this.#missed = 'none';
		this.#passed.clear();
		this.#direct.clear();
		this.#shownRound = [];
		this.playing = this.coming = null;
		this.plan = null;
		this.sheet = null;
		this.facts = null;
		this.repair = null;
		this.loop.clear();
		this.unreachable = false;
		this.state = state;
	}

	async advance(): Promise<void> {
		const era = this.#era;
		if (this.#pending !== null) {
			await this.#applyPending();
			return;
		}

		const looking = this.#looking;
		if (looking !== null && looking.era === era) await looking.done;

		/* Taken, not read: a held file is already out of the queue and would show twice. */
		const ready = this.#ahead;
		this.#ahead = null;
		if (ready !== null && ready.era === era) {
			this.#remember(ready.plays);
			this.#show(ready.plays, ready.plan);
			return;
		}

		if (this.#queue.length <= REFILL_AT && this.#more) await this.#fill();
		if (this.#outdated(era)) return;

		let next = await this.#nextPlayable();
		if (this.#outdated(era)) return;

		/* The run has ended and this cell plays through; only after something played. */
		const again = this.endBehaviour === 'loop_all' && this.#history.length > 0;
		if (next === null && again) {
			next = await this.#startOver(era);
			if (this.#outdated(era)) return;
		}

		if (next === null) {
			// Something shown and now spent, or nothing this account may see: two sentences.
			this.state = this.#history.length ? 'stopped' : 'nothing_here';
			// A run that simply ended is not out of reach, whatever it stepped over on the way.
			const whole = again || this.#history.length === 0;
			this.unreachable = whole && this.#missed === 'unreached';
			this.playing = null;
			this.plan = null;
			return;
		}

		this.#remember(next.plays);
		this.#show(next.plays, next.plan);
	}

	async #startOver(era: number): Promise<Choice | null> {
		const before = this.#round;
		const shown = this.#shownRound;
		this.#shownRound = [];
		this.#missed = 'none';
		this.#offset = 0;
		this.#last = null;
		this.#more = true;
		if (this.sort === RANDOM) this.seed = mintSeed();
		await this.#fill();
		if (this.#outdated(era)) return null;
		// A fresh seed over a source of a few files can deal the round just played again.
		if (this.sort === RANDOM && before !== null && !this.#more) {
			const ended = this.#history.at(-1) ?? null;
			const last = ended === null ? null : keyOf(ended);
			const fresh = this.#queue.map((one) => ({ id: keyOf(one), one }));
			const round = anotherRound(shown, fresh, last, this.#passed, (ids) =>
				showingOrder(ids, (id) => this.#direct.get(id) !== false, DIRECT_TRIES, last)
			);
			this.#queue = round.map((each) => each.one);
			this.#round = round.map((each) => each.id);
		}
		return await this.#nextPlayable();
	}

	#stepOver(id: string): void {
		if (this.#round !== null) this.#passed.add(id);
	}

	#note(unreached: boolean): void {
		if (this.#missed !== 'other') this.#missed = unreached ? 'unreached' : 'other';
	}

	#remember(plays: Plays): void {
		if (this.#round !== null) this.#shownRound.push(keyOf(plays));
		this.#history.push(plays);
		if (this.#history.length > HISTORY) this.#history.shift();
		this.#historyLength = this.#history.length;
	}

	/** Find the next file while there is time, touching nothing on screen. */
	#lookAhead(): void {
		const era = this.#era;
		if (this.#looking !== null || this.#ahead !== null) return;
		const done = this.#find(era);
		this.#looking = { era, done };
		void done.finally(() => {
			if (this.#looking?.done === done) this.#looking = null;
		});
	}

	async #find(era: number): Promise<void> {
		try {
			if (this.#queue.length <= REFILL_AT && this.#more) await this.#fill();
			if (this.#outdated(era)) return;
			const next = await this.#nextPlayable();
			if (this.#outdated(era) || next === null) return;
			this.#ahead = { era, plays: next.plays, plan: next.plan };
		} catch {
			// A failed early lookup must not stop the cell.
		}
	}

	/** The file before, stepping over any that can't be reached now; with none, nothing moves. */
	async back(): Promise<void> {
		if (!this.hasBack) return;
		const era = this.#era;
		const was = this.state;
		const current = this.#history.pop() as Plays;
		this.state = 'loading';
		for (let previous = this.#history.at(-1); previous; previous = this.#history.at(-1)) {
			this.#historyLength = this.#history.length;
			let plan: PlaybackPlan | null;
			try {
				plan = await this.#planOr(previous.file.id);
			} catch {
				if (this.#outdated(era)) return;
				this.problem = PLAN_UNASKED;
				this.state = 'failed';
				return;
			}
			if (this.#outdated(era)) return;
			if (plan !== null) {
				this.#show(previous, plan);
				return;
			}
			// Moved on while this was asked: what plays now stays.
			if (this.#history.at(-1) !== previous) return;
			this.#history.pop();
		}
		this.#history.push(current);
		this.#historyLength = this.#history.length;
		this.state = was;
	}

	/** The file could not be played here, or reached; a few in a row and the cell holds on why. */
	async failed(reason: string | null = null, unreachable = false): Promise<void> {
		this.#failures += 1;
		this.unreachable = unreachable;
		if (reason !== null) this.problem = reason;
		this.state = 'failed';
		if (this.endBehaviour === 'once' || this.#failures >= GIVE_UP_AFTER) return;
		await this.advance();
	}

	async ended(): Promise<void> {
		if (this.#pending !== null) {
			await this.#applyPending();
			return;
		}
		// A Loop goes round whatever the end rule says: the rule is about a file's end.
		if (this.endBehaviour === 'loop_one' || this.plays?.kind === 'loop') {
			// A still has no replay and needs none: a picture stays and a GIF loops on its own.
			this.replay?.();
			return;
		}
		if (this.endBehaviour === 'once') {
			this.state = 'stopped';
			return;
		}
		this.#ending = true;
		try {
			await this.advance();
		} finally {
			this.#ending = false;
		}
	}

	/** Moving on from a file that ended, whose element is paused. */
	#ending = false;

	/** Arm a Loop's ends and start inside them; by a seek where the element already has the file. */
	#hold(loop: CarriedLoop, file: Playable, onScreen: boolean): void {
		this.loop.arm(file.id, loop.from, loop.to);
		if (onScreen && this.seek !== null) {
			if (this.#ending) this.replay?.();
			else this.seek(loop.from);
			return;
		}
		// Only a video's element takes a start: left on a still, it would land on the next file.
		if (file.media_type !== 'video') return;
		const at = this.resumeAt;
		if (at === null || at < loop.from || at >= loop.to) this.resumeAt = loop.from;
	}

	/**
	 * The element refused the file as planned. The server is asked again: a file moved since is out
	 * of reach, never converted or held against its codec; a direct or copied video is converted
	 * once; anything else is `failed`.
	 */
	async refused(): Promise<void> {
		const file = this.playing;
		const plan = this.plan;
		if (file === null) {
			await this.failed();
			return;
		}
		const direct = plan?.route === 'direct' || plan?.route === 'remux';
		const converts = direct && file.media_type === 'video' && this.#fellBack !== file.id;
		const codec = this.facts?.vcodec;
		const era = this.#era;
		if (converts) this.#fellBack = file.id;
		const answer = await this.#planOr(file.id, () =>
			converts ? planFor(file.id, capabilitiesWithout(codec), { fallback: true }) : planFor(file.id)
		).catch(() => undefined);
		if (converts && answer !== null) refused(codec);
		if (this.#outdated(era) || this.plan !== plan || this.playing?.id !== file.id) return;
		if (!converts || answer?.route !== 'transcode') {
			await this.failed(null, answer === null);
			return;
		}
		if (this.position > 0) this.resumeAt = this.position;
		this.plan = answer;
		this.state = answer.streamable ? 'ready' : 'waiting';
	}

	/** A stalled stream is asked for again on its old plan: move on if its file was moved since. */
	async reconnecting(): Promise<void> {
		const file = this.playing;
		const plan = this.plan;
		const from = this.position;
		if (file === null) return;
		const era = this.#era;
		const answer = await this.#planOr(file.id).catch(() => undefined);
		if (answer !== null || this.#outdated(era) || this.plan !== plan) return;
		// Playing again: what the server can open now no longer matters to it.
		if (this.playing?.id !== file.id || this.position > from + 1) return;
		await this.failed(null, true);
	}

	/** Something is playing, or a picture is on screen: the only honest end to a run of failures. */
	started(): void {
		this.#failures = 0;
		// A picture is drawn, never decoded as a video, so it proves no codec.
		this.#startedOn = this.playing?.media_type === 'video' ? this.playing.id : null;
		this.#prove();
		/* Found on the element starting, so the opening draw has no four cells asking together. */
		void this.#lookAhead();
	}

	/** A codec this window played itself is believed from then on (`played`). */
	#prove(): void {
		const route = this.plan?.route;
		if (this.#startedOn === null || this.#startedOn !== this.playing?.id) return;
		if (route === 'direct' || route === 'remux') played(this.facts?.vcodec, this.facts?.bit_depth);
	}

	#show(plays: Plays, plan: PlaybackPlan): void {
		const { file } = plays;
		this.problem = null;
		this.unreachable = false;
		this.#fellBack = null;
		const onScreen = this.playing?.id === file.id && this.plan?.url === plan.url;
		if (plays.kind === 'loop') this.#hold(plays.loop, file, onScreen);
		this.#put(plays);
		if (!this.loop.owns(file.id)) this.loop.clear();
		this.plan = plan;
		this.quality = null;
		this.sheet = null;
		this.facts = null;
		this.repair = null;
		// Not a failure: a cell waiting on the install's one transcoder.
		this.state = plan.streamable ? 'ready' : 'waiting';
		void this.#readDetail(file.id);
	}

	/** Fetch the scrub strip and facts for the file on screen; a failure leaves it playing. */
	async #readDetail(id: string): Promise<void> {
		const era = this.#era;
		try {
			const detail = await api.get<
				{ sprite?: SpriteSheet | null; playback_repair?: string | null } & FileFacts
			>(`/assets/${id}`);
			if (this.#outdated(era) || this.playing?.id !== id) return;
			this.sheet = detail.sprite ?? null;
			this.repair = detail.playback_repair ?? null;
			this.facts = {
				width: detail.width,
				height: detail.height,
				container: detail.container,
				size_bytes: detail.size_bytes,
				vcodec: detail.vcodec,
				acodec: detail.acodec,
				fps: detail.fps,
				bit_depth: detail.bit_depth
			};
			this.#prove();
		} catch {
			// No preview above the scrubber and no facts in the panel. Everything else still works.
		}
	}

	/**
	 * The next file this cell can play: direct preferred among a few, and those passed over go back
	 * to the front in order (`showingOrder` predicts it). A handed list plays in the order it was
	 * picked, so there only a file still waiting to be converted is passed over.
	 */
	async #nextPlayable(): Promise<Choice | null> {
		const era = this.#era;
		const taken = new Set(this.elsewhere());
		if (this.holds !== null) taken.add(this.holds);
		const found = await this.#gather(era, taken);
		if (found === null) return null;
		const { fallback, held, looked } = found;
		let { chosen } = found;

		chosen ??= fallback;
		if (chosen === null && held !== null) {
			const plan = await this.#planOr(held.file.id).catch(() => undefined);
			if (this.#outdated(era)) return null;
			if (plan && plan.route !== 'unread') chosen = { plays: held, plan };
			else this.#note(plan === null);
		}
		if (chosen === null) return null;
		const picked = chosen.plays;
		this.#queue.unshift(...looked.filter((one) => one !== picked));
		return chosen;
	}

	/** Played now rather than passed over. A handed list keeps its order, shuffled ones apart. */
	#takes(plan: PlaybackPlan): boolean {
		if (this.#list === null || this.sort === RANDOM) return plan.route === 'direct';
		return plan.route === 'direct' || plan.streamable;
	}

	async #gather(
		era: number,
		taken: Set<string>
	): Promise<{
		chosen: Choice | null;
		fallback: Choice | null;
		held: Plays | null;
		looked: Plays[];
	} | null> {
		let chosen: Choice | null = null;
		let fallback: Choice | null = null;
		let held: Plays | null = null;
		const looked: Plays[] = [];
		let converted = 0;

		while (this.#queue.length) {
			const one = this.#queue.shift() as Plays;
			const key = keyOf(one);
			if (taken.has(key)) {
				held ??= one;
				looked.push(one);
				if (this.#queue.length <= REFILL_AT && this.#more) await this.#fill();
				if (this.#outdated(era)) return null;
				continue;
			}
			let plan: PlaybackPlan | null;
			try {
				plan = await this.#planOr(one.file.id);
			} catch {
				// An unattended run steps over a file the server would not answer about.
				if (this.#outdated(era)) return null;
				this.#note(false);
				continue;
			}
			if (this.#outdated(era)) return null;
			// A file Sift has not read is stepped over; the ask itself queues the read.
			if (plan === null || plan.route === 'unread') {
				this.#note(plan === null);
				this.#stepOver(key);
				continue;
			}
			this.#passed.delete(key);
			if (this.#round !== null) this.#direct.set(key, plan.route === 'direct');
			looked.push(one);
			if (this.#takes(plan)) {
				chosen = { plays: one, plan };
				break;
			}
			fallback ??= { plays: one, plan };
			converted += 1;
			if (converted >= DIRECT_TRIES) break;
			if (this.#queue.length <= REFILL_AT && this.#more) await this.#fill();
			if (this.#outdated(era)) return null;
		}
		return { chosen, fallback, held, looked };
	}

	/** The server's plan for this file; null on a 404 and for a file no copy of which can be
	 * read now (gone from its folder, or its drive away); anything else asked once more. */
	async #planOr(id: string, ask = () => planFor(id)): Promise<PlaybackPlan | null> {
		for (let attempt = 0; ; attempt += 1) {
			try {
				const plan = await ask();
				return plan.unreadable ? null : plan;
			} catch (error) {
				if (error instanceof ApiError && error.status === 404) return null;
				if (attempt >= 1) throw error;
			}
		}
	}

	/** The next page of what this cell plays: its handed list, or its filter's. */
	async #page(): Promise<CellPage> {
		if (this.#list !== null) {
			if (this.#offset === 0 && this.sort === RANDOM) this.#list = shuffled(this.#list);
			const page = await listedPage(this.#list, this.#offset, this.#listKind);
			return { ...page, total: this.#list.length, refusal: null };
		}
		return filteredPage(this.query, this.#last, this.#offset);
	}

	/** Add the source's next page to the run; a shuffle's pages are already shuffled. */
	async #fill(): Promise<void> {
		const era = this.#era;
		if (this.#filling === era || !this.#more) return;
		this.#filling = era;
		const opening = this.#offset === 0 && this.#last === null;
		if (opening) {
			this.#round = null;
			this.#shownRound = [];
		}
		try {
			const page = await this.#page();
			if (this.#outdated(era)) return;
			this.refusal = page.refusal;
			this.#offset += page.read;
			this.#last = page.items.at(-1)?.file.id ?? this.#last;
			this.#more = page.read > 0 && this.#offset < page.total;
			this.#queue.push(...page.items);
			if (opening) {
				this.#round = this.#more ? null : page.items.map(keyOf);
				const round = new Set(this.#round);
				for (const id of this.#passed) if (!round.has(id)) this.#passed.delete(id);
				for (const id of this.#direct.keys()) if (!round.has(id)) this.#direct.delete(id);
			}
		} catch {
			this.#more = false;
			this.refusal = null;
		} finally {
			// Only this era's flag: an older fill must not clear the one that replaced it.
			if (this.#filling === era) this.#filling = null;
		}
	}
}
