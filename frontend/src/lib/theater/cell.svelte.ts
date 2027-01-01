import { api } from '$lib/api/client';
import { Loop } from '$lib/player/loop.svelte';
import { loudness } from '$lib/player/loudness.svelte';
import type { PlaybackPlan, Quality } from '$lib/player/playback';
import { played, refused } from '$lib/player/capabilities';
import type { FileFacts } from '$lib/player/facts';
import { isLoopMode, type LoopMode } from '$lib/player/loop-modes';

const SIMILARITY = 'similarity';

export const PLAN_UNASKED = "Sift couldn't play this file. Click Next to play another one.";
import { savedQuery } from '$lib/search/search.svelte';
import { newSittingId } from '$lib/player/sitting.svelte';
import { mintSeed, RANDOM } from '$lib/grid/sort-state.svelte';
import { DEFAULT_ASPECT, isAspect, ratioOf, type AspectId } from './aspects';
import { anotherRound, showingOrder } from './orders';
import type { SpriteSheet } from '$lib/player/trickplay';
import { filteredPage, type CellPage } from './filtered';
import { Plans } from './plans';
import { listAfter, listedPage, shuffled } from './listed';
import { asFile, carried, keptPlays, keyOf, titleOf } from './plays';
import type { CellPicture, CellSitting } from './cell-parts';
import type { CarriedLoop, Handed, Plays } from './plays';
import type { components } from '$lib/api/schema';

/* LIVE: followed by routes/theater/+page.svelte (the wall opened again on the settings bell) */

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
	| 'favorite'
	| 'rating'
	| 'concealed'
>;

export type SavedCell = components['schemas']['CellBody-Output'];

export const MEDIA_KINDS = ['video_gif', 'all'] as const;
export type MediaKind = (typeof MEDIA_KINDS)[number];

export type Ordering = 'in_order' | 'shuffle';

const NOTHING_ELSEWHERE: ReadonlySet<string> = new Set();

function isMediaKind(value: string): value is MediaKind {
	return (MEDIA_KINDS as readonly string[]).includes(value);
}

const REFILL_AT = 8;

const HISTORY = 40;

const DIRECT_TRIES = 4;

const GIVE_UP_AFTER = 3;

type CellState = 'empty' | 'loading' | 'ready' | 'waiting' | 'stopped' | 'nothing_here' | 'failed';

type Choice = { plays: Plays; plan: PlaybackPlan };

let counter = 0;

export class Cell {
	readonly key = `cell-${++counter}`;

	source = $state('');
	mediaKind = $state<MediaKind>('video_gif');

	get ordering(): Ordering {
		return this.sort === RANDOM ? 'shuffle' : 'in_order';
	}

	elsewhere: () => ReadonlySet<string> = () => NOTHING_ELSEWHERE;

	get nextUp(): string | null {
		return this.#ahead === null ? null : keyOf(this.#ahead.plays);
	}
	aspect = $state<AspectId>(DEFAULT_ASPECT);
	endBehaviour = $state<LoopMode>('loop_all');
	timerSeconds = $state<number | null>(null);

	get volume(): number {
		return loudness.level;
	}

	set volume(level: number) {
		loudness.set(level);
	}

	muted = $state(true);

	position = $state(0);

	resumeAt = $state<number | null>(null);
	problem = $state<string | null>(null);
	duration = $state(0);
	rate = $state(1);
	seek: ((seconds: number) => void) | null = $state(null);
	replay: (() => void) | null = $state(null);
	shot: (() => CellPicture) | null = $state(null);
	changeQuality: ((quality: Quality) => void) | null = $state(null);
	quality = $state<Quality | null>(null);

	factsOpen = $state(false);
	timing = $state(false);
	qualityOpen = $state(false);

	paused = $state(false);

	state = $state<CellState>('empty');

	#started = $state<Plays | null>(null);

	get playing(): Playable | null {
		return this.#started?.file ?? null;
	}

	set playing(file: Playable | null) {
		this.#put(file === null ? null : asFile(file));
	}

	#put(next: Plays | null): void {
		if (this.plays?.kind === 'loop' && next?.kind !== 'loop') this.loop.clear();
		this.#started = next;
	}

	get plays(): Plays | null {
		return carried(this.#started, this.loop);
	}

	get holds(): string | null {
		return this.#started === null ? null : keyOf(this.#started);
	}

	get title(): string | null {
		const now = this.plays;
		return now === null ? null : titleOf(now);
	}

	plan = $state<PlaybackPlan | null>(null);

	repair = $state<string | null>(null);
	sheet = $state<SpriteSheet | null>(null);
	facts = $state<FileFacts | null>(null);

	readonly loop = new Loop();

	#queue: Plays[] = [];
	#history: Plays[] = [];
	#historyLength = $state(0);
	#ahead: { era: number; plays: Plays; plan: PlaybackPlan } | null = null;
	#looking: { era: number; done: Promise<void> } | null = null;
	#filling: number | null = null;
	#sitting: CellSitting | null = null;
	#era = 0;
	#offset = 0;
	#last: string | null = null;
	#more = true;
	#round: string[] | null = null;
	#passed = new Set<string>();
	#direct = new Map<string, boolean>();
	#shownRound: string[] = [];

	#failures = 0;

	#fellBack: string | null = null;
	#startedOn: string | null = null;

	#list = $state.raw<Handed[] | null>(null);

	#listKind = $state<MediaKind>('all');

	get kindPlayed(): MediaKind {
		return this.#list === null ? this.mediaKind : this.#listKind;
	}

	playOnly(kind: MediaKind): void {
		this.mediaKind = this.#listKind = kind;
		void this.restart();
	}

	get listed(): boolean {
		return this.#list !== null;
	}

	async playList(handed: readonly Handed[]): Promise<void> {
		this.#pending = null;
		this.#list = [...handed];
		this.#listKind = 'all';
		this.orderBy(null);
		await this.restart();
	}

	get listAfter(): Handed[] | null {
		const list = this.#list;
		if (list === null) return null;
		return listAfter(list, this.#started);
	}

	sort = $state<string | null>(RANDOM);

	seed = $state<number | null>(mintSeed());

	orderBy(next: string | null): void {
		this.sort = next;
		this.seed = next === RANDOM ? mintSeed() : null;
	}

	get query(): Record<string, string> {
		const asked: Record<string, string> = {};
		if (this.source.trim()) asked.q = this.source.trim();
		if (this.sort) asked.sort = this.sort;
		if (this.sort === RANDOM && this.seed !== null) asked.seed = String(this.seed);
		if (this.mediaKind === 'video_gif') asked.screen_media = 'video|gif';
		return asked;
	}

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

	measured = $state<{ file: string; width: number; height: number } | null>(null);

	unreachable = $state(false);
	refusal = $state<string | null>(null);
	#missed: 'none' | 'unreached' | 'other' = 'none';
	readonly #plans = new Plans();

	posterSize = $state<{ file: string; width: number; height: number } | null>(null);

	coming = $state<Playable | null>(null);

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

	#written = $state('');

	#pending = $state<string | null>(null);

	get narrowingWaits(): boolean {
		return this.#pending !== null;
	}

	get narrowing(): URLSearchParams {
		if (this.#pending !== null) return new URLSearchParams(this.#pending);
		const held = new URLSearchParams(this.#written);
		const same = savedQuery(new URLSearchParams(this.#written).toString()) === this.source;
		const out = same ? held : new URLSearchParams(this.source ? { q: this.source } : {});
		out.delete('sort');
		if (this.sort) out.set('sort', this.sort);
		return out;
	}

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

	adopt(saved: SavedCell): void {
		this.#take(saved);
		void this.restart();
	}

	takeEmpty(saved: SavedCell): void {
		this.#take(saved);
		this.release();
	}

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

	#outdated(era: number): boolean {
		return era !== this.#era;
	}

	async startOn(file: Playable, at = 0): Promise<void> {
		await this.#begin(asFile(file), at);
	}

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
			plan = await this.#plans.of(file.id);
		} catch {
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

	async resumeOn(
		saved: SavedCell,
		kept: Handed,
		at = 0,
		list: readonly Handed[] | null = null,
		listKind: MediaKind = 'all'
	): Promise<void> {
		this.#take(saved, list, listKind);
		const era = ++this.#era;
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
		this.orderBy(typeof saved.sort === 'string' && saved.sort ? saved.sort : null);
		this.aspect = isAspect(saved.aspect) ? saved.aspect : DEFAULT_ASPECT;
	}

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

	async somethingElse(): Promise<void> {
		if (this.#list !== null) this.#list = shuffled(this.#list);
		await this.restart(this.holds);
	}

	#leaveOut(key: string | null): void {
		if (key === null) return;
		const rest = this.#queue.filter((one) => keyOf(one) !== key);
		if (rest.length > 0 || this.#more) this.#queue = rest;
	}

	async reorder(): Promise<void> {
		this.#era += 1;
		this.#queue = [];
		this.#ahead = null;
		this.#offset = 0;
		this.#last = null;
		this.#more = true;
		await this.#fill();
	}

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

	#moves = 0;

	async advance(): Promise<void> {
		this.#moves += 1;
		const era = this.#era;
		if (this.#pending !== null) {
			await this.#applyPending();
			return;
		}

		const looking = this.#looking;
		if (looking !== null && looking.era === era) await looking.done;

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

		const again = this.endBehaviour === 'loop_all' && this.#history.length > 0;
		if (next === null && again) {
			next = await this.#startOver(era);
			if (this.#outdated(era)) return;
		}

		if (next === null) {
			this.state = this.#history.length ? 'stopped' : 'nothing_here';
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
		} catch {}
	}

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
				plan = await this.#plans.of(previous.file.id);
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
			if (this.#history.at(-1) !== previous) return;
			this.#history.pop();
		}
		this.#history.push(current);
		this.#historyLength = this.#history.length;
		this.state = was;
	}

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
		if (this.endBehaviour === 'loop_one' || this.plays?.kind === 'loop') {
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

	#ending = false;

	#hold(loop: CarriedLoop, file: Playable, onScreen: boolean): void {
		this.loop.arm(file.id, loop.from, loop.to);
		if (onScreen && this.seek !== null) {
			if (this.#ending) this.replay?.();
			else this.seek(loop.from);
			return;
		}
		if (file.media_type !== 'video') return;
		const at = this.resumeAt;
		if (at === null || at < loop.from || at >= loop.to) this.resumeAt = loop.from;
	}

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
		const answer = await (
			converts ? this.#plans.converted(file.id, codec) : this.#plans.of(file.id)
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

	async reconnecting(): Promise<void> {
		const file = this.playing;
		const plan = this.plan;
		const from = this.position;
		if (file === null) return;
		const era = this.#era;
		const answer = await this.#plans.of(file.id).catch(() => undefined);
		if (answer !== null || this.#outdated(era) || this.plan !== plan) return;
		if (this.playing?.id !== file.id || this.position > from + 1) return;
		await this.failed(null, true);
	}

	async lookAgain(): Promise<void> {
		const era = this.#era;
		const [moves, held, at] = [this.#moves, this.plays, this.position];
		const id = held?.file.id ?? this.#plans.away;
		if (!this.unreachable || id === null) return;
		const plan = await this.#plans.of(id).catch(() => null);
		if (plan === null || this.#outdated(era) || this.#moves !== moves) return;
		if (held === null) return this.restart();
		this.playing = null;
		this.plan = null;
		await this.#begin(held, at);
	}

	started(): void {
		this.#failures = 0;
		this.#startedOn = this.playing?.media_type === 'video' ? this.playing.id : null;
		this.#prove();
		void this.#lookAhead();
	}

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
		this.state = plan.streamable ? 'ready' : 'waiting';
		void this.#readDetail(file.id);
	}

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
		} catch {}
	}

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
			const plan = await this.#plans.of(held.file.id).catch(() => undefined);
			if (this.#outdated(era)) return null;
			if (plan && plan.route !== 'unread') chosen = { plays: held, plan };
			else this.#note(plan === null);
		}
		if (chosen === null) return null;
		const picked = chosen.plays;
		this.#queue.unshift(...looked.filter((one) => one !== picked));
		return chosen;
	}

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
				plan = await this.#plans.of(one.file.id);
			} catch {
				if (this.#outdated(era)) return null;
				this.#note(false);
				continue;
			}
			if (this.#outdated(era)) return null;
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

	async #page(): Promise<CellPage> {
		if (this.#list !== null) {
			if (this.#offset === 0 && this.sort === RANDOM) this.#list = shuffled(this.#list);
			const page = await listedPage(this.#list, this.#offset, this.#listKind);
			return { ...page, total: this.#list.length, refusal: null };
		}
		return filteredPage(this.query, this.#last, this.#offset);
	}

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
			if (this.#filling === era) this.#filling = null;
		}
	}
}
