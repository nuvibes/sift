import { api } from '$lib/api/client';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { refusalIn } from '$lib/search/refusal';
import { readStored, writeStored } from '$lib/shell/remembered.svelte';
import type { components } from '$lib/api/schema';
import { filesLeaving, type OpinionPatch } from '$lib/library/changes.svelte';
import { tick } from 'svelte';
import {
	CAPTION_HEIGHT,
	PAGE_SCREENS,
	SIZE_STEPS,
	averageAspect,
	fillRows,
	fillRowsFromEnd,
	GRID_GUTTER,
	targetRowHeight as rowHeightFor,
	itemsToFill,
	rowsThatFit,
	snapRowHeight,
	wallOf,
	type LaidOutRow,
	type Layable,
	type SizeStep
} from './justify';
import {
	lastKept,
	layPage,
	movedBy,
	newcomers,
	seamFor,
	withoutNewcomers,
	type WallReader
} from './coming-in';
import { heardWidth, lastOf, widened } from './shuffle-width';
import { layJoined, lowered, movedSeam, roomAbove } from './joined';
import { FAVORITED_ORDERS } from './sort-state.svelte';

/* LIVE: followed by lib/components/AssetGrid.svelte (the page on screen read again on the arrivals and library bells: catchUp) */

type OnEveryWall = keyof components['schemas']['CollectionItem'];

export type GridItem = Pick<components['schemas']['AssetSummary'], OnEveryWall> &
	Partial<Omit<components['schemas']['AssetSummary'], OnEveryWall>> &
	Partial<
		Pick<
			components['schemas']['LoopSummary'],
			'asset_id' | 'still' | 'start_ms' | 'end_ms' | 'tags' | 'whole' | 'name'
		>
	>;

export function stretchOf(item: GridItem): { at?: number; until?: number } {
	if (item.whole === true) return {};
	return { at: item.start_ms, until: item.end_ms };
}

type OnEveryPage = Exclude<keyof components['schemas']['CollectionContents'], 'items'>;

export type AssetPage = Pick<components['schemas']['AssetPageResponse'], OnEveryPage> &
	Partial<Omit<components['schemas']['AssetPageResponse'], OnEveryPage | 'items'>> & {
		items: GridItem[];
	};

function bytesOf(page: object): number | null {
	const said = (page as { total_bytes?: number | null }).total_bytes;
	return typeof said === 'number' ? said : null;
}
export type FilterProblem = components['schemas']['FilterProblem'];
export type NarrowedToUsername = components['schemas']['NarrowedToUsername'];

const SIDEWAYS_ROW = 84;

const SIZE_KEY = 'sift.grid.rowHeight';

function rememberedSize(): SizeStep | null {
	const held = Number(readStored(SIZE_KEY));
	return SIZE_STEPS.find((step) => step === held) ?? null;
}

export function rememberSize(height: SizeStep): void {
	writeStored(SIZE_KEY, String(height));
}

class GridSize {
	step = $state<SizeStep | null>(rememberedSize());

	set(next: SizeStep): void {
		this.step = next;
		rememberSize(next);
	}
}

export const gridSize = new GridSize();

export const SERVER_PAGE_CAP = 200;

export const MOST_SELECTED = 1000;

const MAX_FETCHES = 3;

const PLANNED_ASPECT = 9 / 16;

const FIRST_ASK_ASPECT = 3 / 4;

const CONTINUABLE = new Set([
	'newest',
	'oldest',
	'name_az',
	'name_za',
	'longest',
	'shortest',
	'largest',
	'smallest',
	'random'
]);

export type WallQuery = Record<string, string | readonly string[]>;

export async function readList(
	source: RowSource,
	query: WallQuery,
	ask: Record<string, string | number>
): Promise<AssetPage> {
	const answer = await api.get(source.path, { query: widened({ ...query, ...ask }) });
	heardWidth(query, answer);
	return answer;
}

export async function readBlock(
	source: RowSource,
	query: WallQuery,
	offset: number,
	limit: number
): Promise<GridItem[]> {
	const asked = { offset, limit: Math.min(limit, SERVER_PAGE_CAP) };
	return (await readList(source, query, asked)).items;
}

export async function positionIn(
	source: RowSource,
	query: WallQuery,
	id: string
): Promise<number | null> {
	try {
		const answer = await readList(source, query, { from: id, limit: 1 });
		return answer.items[0]?.id === id ? answer.offset : null;
	} catch {
		return null;
	}
}

export function continuable(query: WallQuery): boolean {
	if (flagged(lastOf(query.pinned_first)) || query.photo_set) return false;
	return CONTINUABLE.has(lastOf(query.sort) ?? 'newest');
}

function flagged(value: string | undefined): boolean {
	return value !== undefined && value !== '' && value !== '0' && value !== 'false';
}

export type PageStart =
	{ at: number } | { from: string; near?: number | null } | { endingAt: number } | { last: true };

export interface WallHandle {
	forget: (id: string) => void;
	row: (id: string) => GridItem | undefined;
}

export type WallPath = '/assets' | '/loops' | `/collections/${string}/items`;

export interface RowSource {
	path: WallPath;
	anchored: boolean;
	sorts: readonly string[] | null;
	adds?: readonly string[];
	drops?: readonly string[];
	says?: Readonly<Record<string, string>>;
	kept?: Readonly<Record<string, string>>;
	filterable: true | string;
	files?: Readonly<Record<string, string>>;
	captioned?: boolean;
	noun?: string;
}

export const LOOP_SOURCE: RowSource = {
	path: '/loops',
	anchored: true,
	sorts: ['newest', 'oldest', 'edited', 'name_az', 'name_za', 'largest', 'smallest'],
	says: {
		newest: 'Recently created',
		oldest: 'Oldest created',
		largest: 'Longest',
		smallest: 'Shortest'
	},
	filterable: true,
	files: { loops: 'any' },
	captioned: true,
	noun: 'Loops'
};

export const ASSET_SOURCE: RowSource = {
	path: '/assets',
	anchored: true,
	kept: {},
	sorts: null,
	filterable: true
};

export const FAVORITES_SOURCE: RowSource = {
	...ASSET_SOURCE,
	adds: FAVORITED_ORDERS,
	drops: ['favorite'],
	files: { fav: 'yes' }
};

type Known = {
	total: number;
	totalBytes: number | null;
	complete: boolean;
	problems: FilterProblem[];
	username: NarrowedToUsername | null;
};

function knownFrom(answer: AssetPage): Known {
	return {
		total: answer.total,
		totalBytes: bytesOf(answer),
		complete: answer.complete ?? true,
		problems: answer.problems ?? [],
		username: answer.username ?? null
	};
}

export function stillListed(items: GridItem[]): GridItem[] {
	if (filesLeaving.size === 0) return items;
	return items.filter((item) => !filesLeaving.has(item.asset_id ?? item.id));
}

function takeFresh(
	items: GridItem[],
	taken: Set<string>,
	collected: GridItem[],
	fromEnd: boolean
): void {
	const fresh = items.filter((item) => !taken.has(item.id));
	for (const item of fresh) taken.add(item.id);
	if (fromEnd) collected.unshift(...fresh);
	else collected.push(...fresh);
}

function askFor(
	query: WallQuery,
	start: PageStart,
	read: { attempt: number; fromEnd: boolean; size: number; at: number },
	collected: readonly GridItem[]
): Record<string, string | number | boolean | readonly string[]> {
	const { attempt, fromEnd, size, at } = read;
	const asked: Record<string, string | number | boolean | readonly string[]> = {
		...query,
		limit: size
	};
	const last = collected[collected.length - 1];
	if ('from' in start && attempt === 0) {
		asked.from = start.from;
		if (start.near !== undefined && start.near !== null) asked.near = start.near;
	} else if (!fromEnd && attempt > 0 && last !== undefined && continuable(query)) {
		asked.after = last.id;
	} else asked.offset = at;
	return asked;
}

interface ReadOptions {
	quiet?: boolean;
	fetches?: boolean;
	taken?: boolean;
}

const NOBODY: ReadonlySet<string> = new Set();

function beganAt(start: PageStart, answer?: AssetPage): number {
	if ('at' in start) return Math.max(0, start.at);
	return 'from' in start ? (answer?.offset ?? 0) : 0;
}

export class Grid {
	readonly source: RowSource;

	constructor(source: RowSource = ASSET_SOURCE) {
		this.source = source;
	}

	items = $state<GridItem[]>([]);
	total = $state(0);
	totalBytes = $state<number | null>(null);
	loading = $state(false);
	failed = $state<string | null>(null);
	failure = $state<unknown>(null);

	get refused(): string | null {
		return refusalIn(this.problems);
	}

	get nothingToDraw(): boolean {
		if (this.items.length > 0 || this.loading) return false;
		return !(this.total > 0 && filesLeaving.size > 0);
	}

	loaded = $state(0);

	offset = $state(0);

	forgottenFirst: string | undefined;

	fromStart = $state(false);

	reader: WallReader | null = null;

	cameIn = NOBODY;

	showing = $state<string | null>(null);

	reading = $state(false);

	filling = $state(false);

	#said = { offset: 0, shown: 0, total: 0 };

	readonly said = $derived.by(() => {
		const now = { offset: this.offset, shown: this.wall.tiles.length, total: this.total };
		if (!this.loading && !this.filling) this.#said = now;
		return this.#said;
	});

	#landedTotal = 0;

	screenHeight = $state(0);

	complete = $state(true);
	problems = $state<FilterProblem[]>([]);
	username = $state<NarrowedToUsername | null>(null);

	#generation = 0;
	#quietOwed = false;
	#about = '';
	#left = new Set<string>();
	#askedFor: string | null = null;
	#askedFrom: PageStart | null = null;

	containerWidth = $state(0);
	get sizeOverride(): number | null {
		return gridSize.step;
	}

	set sizeOverride(next: number | null) {
		if (next === null) return;
		gridSize.set(next as SizeStep);
	}

	gutter = GRID_GUTTER;

	leftOutAsked = $state(false);

	readonly #rowsSayWhy = $derived(this.items.some((item) => Boolean(item.left_out)));

	get caption(): number {
		return this.source.captioned || this.leftOutAsked || this.#rowsSayWhy ? CAPTION_HEIGHT : 0;
	}

	#fromEnd = $state(false);

	joins = $state(false);
	seam = $state(0);
	#until = $state<string | null>(null);
	above = $state(0);
	ended = $state(false);

	readonly targetRowHeight = $derived(
		phoneWidth.sideways ? SIDEWAYS_ROW : rowHeightFor(gridSize.step, this.containerWidth)
	);

	readonly rowHeight = $derived(
		this.joins
			? this.targetRowHeight
			: snapRowHeight(this.targetRowHeight, this.screenHeight, this.gutter, this.caption)
	);

	readonly rowsPerScreen = $derived(
		rowsThatFit(this.screenHeight, this.rowHeight + this.caption, this.gutter)
	);

	readonly pageRows = $derived.by(() => {
		const perScreen = this.rowsPerScreen;
		for (let screens = PAGE_SCREENS; screens > 1; screens -= 1) {
			if (this.#estimateFor(perScreen * screens, PLANNED_ASPECT) <= SERVER_PAGE_CAP * MAX_FETCHES) {
				return perScreen * screens;
			}
		}
		return perScreen;
	});

	readonly filled = $derived.by(() => {
		const shape = {
			containerWidth: this.containerWidth,
			targetHeight: this.rowHeight,
			gutter: this.gutter,
			rows: this.pageRows
		};
		if (this.joins) {
			const { seam, offset } = this;
			return layJoined(this.items, { ...shape, seam, first: offset === 0, last: this.atTheEnd });
		}
		if (this.#fromEnd) return fillRowsFromEnd(this.items, shape);
		const [seam, until] = [this.seam, this.#until];
		if (seam > 0 || until !== null)
			return layPage(this.items, { ...shape, seam, until, last: this.atTheEnd });
		const page = fillRows(this.items, shape);
		if (!(this.complete && this.atTheEnd) || page.used === this.items.length) return page;
		const tail = fillRows(this.items, { ...shape, rows: shape.rows + 1 });
		return tail.used === this.items.length ? tail : page;
	});

	readonly rows: LaidOutRow[] = $derived(this.filled.rows);

	readonly wall = $derived(lowered(wallOf(this.rows, this.gutter, this.caption), this.above));

	readonly atTheEnd = $derived(
		this.ended || !this.complete || this.offset + this.items.length >= this.total
	);

	readonly nextOffset = $derived(this.offset + this.filled.used);

	readonly byId = $derived(new Map(this.items.map((item) => [item.id, item])));

	setState(id: string, state: OpinionPatch, stillBelongs?: (item: GridItem) => boolean): void {
		this.items = this.items.map((item) =>
			item.id === id
				? {
						...item,
						favorite: state.favorite,
						rating: state.rating,
						views: state.views ?? item.views
					}
				: item
		);

		if (!stillBelongs) return;
		const updated = this.byId.get(id);
		if (updated && !stillBelongs(updated)) {
			this.#keep(this.items.filter((item) => item.id !== id));
			this.#fewer(1);
		}
	}

	#keep(items: GridItem[]): void {
		this.#noteLeft(items);
		this.seam = movedSeam(this.items, this.seam, items);
		this.items = items;
	}

	#noteLeft(next: readonly GridItem[]): void {
		const stay = new Set(next.map((item) => item.id));
		for (const { id } of this.items) if (!stay.has(id)) this.#left.add(id);
	}

	#standAlone(fromEnd: boolean): void {
		this.#until = null;
		if (!this.joins) {
			this.seam = 0;
			return;
		}
		this.seam = fromEnd ? this.items.length : 0;
		this.ended = false;
		if (!this.filling) this.above = this.roomAbove();
	}

	roomAbove(): number {
		const row = this.rowHeight + this.caption + this.gutter;
		return roomAbove(this.offset, this.rows, row, this.screenHeight);
	}

	get pageSize(): number {
		return Math.min(SERVER_PAGE_CAP, this.#estimateFor(this.pageRows, averageAspect(this.items)));
	}

	#estimateFor(rows: number, aspect: number): number {
		return itemsToFill(rows, {
			containerWidth: this.containerWidth,
			rowHeight: this.rowHeight,
			averageAspect: aspect
		});
	}

	async #block(query: WallQuery, offset: number, limit: number): Promise<GridItem[]> {
		return readBlock(this.source, query, offset, limit);
	}

	async everyRow(query: WallQuery): Promise<GridItem[]> {
		const rows: GridItem[] = [];
		const most = Math.min(this.total + SERVER_PAGE_CAP, MOST_SELECTED);
		for (let at = 0; at < most; at += SERVER_PAGE_CAP) {
			const block = await this.#block(query, at, Math.min(SERVER_PAGE_CAP, MOST_SELECTED - at));
			for (const one of block) rows.push(one);
			if (block.length < SERVER_PAGE_CAP) break;
		}
		return rows.slice(0, MOST_SELECTED);
	}

	#show(query: WallQuery, offset: number): void {
		const about = JSON.stringify(query);
		if (about !== this.#about) this.#left.clear();
		this.#about = about;
		this.fromStart = offset === 0;
		this.showing = `${about}\n${offset}`;
	}

	async positionOf(query: WallQuery, id: string): Promise<number | null> {
		return positionIn(this.source, query, id);
	}

	ask(question: string, query: WallQuery, start: PageStart): Promise<void> | null {
		const sizeOnly = question === this.#askedFor && start === this.#askedFrom;
		this.#askedFor = question;
		this.#askedFrom = start;
		if (!sizeOnly) return this.loadAt(query, start);
		const nothing = this.total === 0 && this.items.length === 0;
		return nothing ? null : this.#refit(query, start);
	}

	async #refit(query: WallQuery, start: PageStart): Promise<void> {
		if (this.reading) return;
		const held = { total: this.total, complete: this.complete };
		if (this.#stillWanted(this.items, this.offset, held, this.#fromEnd) <= 0) return;
		const again = this.#fromEnd && !this.joins ? start : { at: this.offset };
		await this.loadAt(query, again, { quiet: true });
	}

	#out: () => Promise<void> = () => Promise.resolve();

	async askAgain(): Promise<void> {
		if (this.reading) await this.#out();
	}

	reread(query: WallQuery, taken: boolean): Promise<void> {
		if (taken && this.reading) return this.askAgain();
		return this.loadAt(query, { at: this.offset }, { quiet: true });
	}

	#spanOf(start: PageStart, { quiet }: ReadOptions): number {
		if (!quiet) return 0;
		if (this.joins) return this.items.length;
		const row = this.#keptRow();
		if (row < 0) return 0;
		const drawn = this.rows.slice(0, row + 1).reduce((sum, one) => sum + one.tiles.length, 0);
		return drawn + ('at' in start ? Math.max(0, this.offset - start.at) : 0);
	}

	#keptRow(): number {
		if (!this.reader) return -1;
		if (this.reader.picking()) return this.rows.length - 1;
		const row = this.reader.row();
		return row === 0 ? -1 : Math.min(this.rows.length - 1, row + this.pageRows);
	}

	#pushedOn(span: number, began: number, total: number): number {
		if (span === 0 || (this.joins && !this.reader?.picking())) return span;
		const above = Math.max(0, began - this.offset);
		return span + Math.max(0, total - this.#landedTotal - above);
	}

	#stop = new AbortController();

	leave(): void {
		this.#generation += 1;
		this.#stop.abort();
	}

	async loadAt(query: WallQuery, start: PageStart, options: ReadOptions = {}): Promise<void> {
		if (this.#holdsBack(options)) return;
		const generation = ++this.#generation;
		this.#stop.abort();
		const { signal } = (this.#stop = new AbortController());
		this.#out = () => this.loadAt(query, start, { ...options, taken: true });
		if (!options.quiet) this.loading = true;
		this.reading = true;
		this.failed = null;

		const endAt = this.#endOf(start);
		const fromEnd = endAt > 0;

		let span = this.#spanOf(start, options);
		const reads = Math.max(MAX_FETCHES, Math.ceil(span / SERVER_PAGE_CAP));
		const collected: GridItem[] = [];
		const taken = new Set<string>();
		let began = beganAt(start);
		let known = {
			total: this.total,
			totalBytes: this.totalBytes,
			complete: true,
			problems: [] as FilterProblem[],
			username: null as NarrowedToUsername | null
		};

		try {
			for (let attempt = 0; attempt < reads; attempt += 1) {
				const wanted = Math.max(
					span - collected.length,
					this.#stillWanted(collected, began, known, fromEnd)
				);
				if (wanted <= 0) break;

				const size = Math.min(wanted, SERVER_PAGE_CAP);
				const at = fromEnd
					? Math.max(0, endAt - collected.length - size)
					: began + collected.length;

				const asked = askFor(query, start, { attempt, fromEnd, size, at }, collected);

				const answer = await api.get(this.source.path, {
					query: widened(asked),
					signal
				});
				if (generation !== this.#generation) return;
				heardWidth(query, answer);

				known = knownFrom(answer);
				if (attempt === 0) {
					began = beganAt(start, answer);
					span = this.#pushedOn(span, began, known.total);
				}
				this.total = known.total;
				this.totalBytes = known.totalBytes;
				takeFresh(answer.items, taken, collected, fromEnd);

				if (answer.items.length < size) break;
				if (fromEnd && at === 0) break;
				this.#drawFirst({ attempt, fromEnd, quiet: options.quiet }, query, collected, began, known);
			}

			if (generation !== this.#generation) return;

			if ('from' in start && collected.length === 0 && began > 0) {
				await this.#stepBack(query, known.total, generation, options);
				return;
			}

			const landed = this.#landedAt(fromEnd, endAt, collected, began);
			const shown = stillListed(collected);
			known = { ...known, total: known.total - (collected.length - shown.length) };
			if (this.#heldBack(shown, options)) return;

			const answer: AssetPage = {
				items: shown,
				total: known.total,
				limit: shown.length,
				offset: landed,
				complete: known.complete,
				problems: known.problems,
				username: known.username,
				total_bytes: known.totalBytes,
				shuffle_width: null
			};
			this.#land(query, answer, known, { collected: shown, fromEnd, quiet: options.quiet });
		} catch (error) {
			if (generation !== this.#generation) return;
			this.#fail(error, options);
		} finally {
			if (generation === this.#generation) {
				this.loading = false;
				this.reading = false;
				this.filling = false;
				this.#payOwed(query, options);
			}
		}
	}

	#heldBack(answer: GridItem[], { quiet, taken, fetches }: ReadOptions): boolean {
		const { reader } = this;
		if (!reader || !quiet || taken) return false;
		const row = fetches ? this.#keptRow() : -1;
		const last = this.rows[row]?.tiles.at(-1)?.id;
		const short = last !== undefined && !answer.some((item) => item.id === last);
		if (reader.still && !short) return false;
		const kept = withoutNewcomers(this.items, answer);
		if (kept === null) return false;
		if (!this.#same(kept)) this.#keep(kept);
		this.loaded = kept.length;
		reader.left(short);
		return true;
	}

	async #stepBack(
		query: WallQuery,
		knownTotal: number,
		generation: number,
		options: ReadOptions
	): Promise<void> {
		if (knownTotal <= 0) {
			const front = await readList(this.source, query, { limit: 1, offset: 0 });
			if (generation !== this.#generation) return;
			this.total = front.total;
			this.totalBytes = bytesOf(front);
		}
		await this.loadAt(query, this.total > 0 ? { last: true } : { at: 0 }, options);
	}

	#landedAt(fromEnd: boolean, endAt: number, collected: GridItem[], began: number): number {
		const base = fromEnd ? Math.max(0, endAt - collected.length) : began;
		return (
			base +
			(fromEnd && !this.joins
				? fillRowsFromEnd(collected, {
						containerWidth: this.containerWidth,
						targetHeight: this.rowHeight,
						gutter: this.gutter,
						rows: this.pageRows
					}).skipped
				: 0)
		);
	}

	#fail(error: unknown, options: { quiet?: boolean }): void {
		if (options.quiet) return;
		this.items = [];
		this.failure = error;
		this.failed =
			error instanceof Error ? error.message : "Sift couldn't load this page. Try again.";
	}

	#land(
		query: WallQuery,
		answer: AssetPage,
		known: Known,
		read: { collected: GridItem[]; fromEnd: boolean; quiet?: boolean }
	): void {
		if (filesLeaving.size === 0) this.forgottenFirst = undefined;
		this.#landedTotal = known.total;
		const alone = !read.quiet || read.fromEnd;
		if (this.#fromEnd === read.fromEnd && this.#same(answer.items)) {
			this.offset = answer.offset;
			if (alone) this.#standAlone(read.fromEnd);
			if (!read.quiet) this.#show(query, answer.offset);
			this.total = known.total;
			this.totalBytes = known.totalBytes;
			this.complete = known.complete;
			this.problems = known.problems;
			this.username = known.username;
			return;
		}
		const looked = alone ? null : this.#lookedAt();
		if (looked) this.#comeIn(looked.row, read.collected);
		else this.#keep(read.collected);
		this.#fromEnd = read.fromEnd;
		this.offset = answer.offset;
		this.ended = false;
		if (alone) this.#standAlone(read.fromEnd);
		if (!read.quiet) this.#show(query, answer.offset);
		this.loaded = read.collected.length;
		this.total = known.total;
		this.totalBytes = known.totalBytes;
		this.complete = known.complete;
		this.problems = known.problems;
		this.username = known.username;
		looked?.landed();
	}

	#lookedAt(): { row: number; landed: () => void } | null {
		const { reader } = this;
		if (!reader) return null;
		const row = reader.row();
		const first = this.rows[row]?.tiles[0]?.id;
		const { tiles } = this.wall;
		const were = tiles.slice(
			Math.max(
				0,
				tiles.findIndex((tile) => tile.id === first)
			)
		);
		const held = this.items;
		const landed = () => {
			const files = newcomers(held, this.items);
			this.cameIn = new Set(files.map((item) => item.id));
			void tick().then(() => (this.cameIn = NOBODY));
			const by = row === 0 || this.joins ? 0 : movedBy(were, this.wall.tiles);
			const fresh = files.filter((item) => !this.#left.has(item.id));
			reader.cameIn(fresh.length, by);
		};
		return { row, landed };
	}

	#comeIn(row: number, items: GridItem[]): void {
		if (this.joins && (row > 0 || this.offset > 0)) return this.#keep(items);
		const page = { items: this.items, rows: this.rows, seam: this.seam };
		this.#noteLeft(items);
		this.#until = lastKept(page, this.#keptRow(), items);
		this.seam = seamFor(page, row, items);
		this.items = items;
	}

	#drawFirst(
		read: { attempt: number; fromEnd: boolean; quiet?: boolean },
		query: WallQuery,
		collected: readonly GridItem[],
		began: number,
		known: Known
	): void {
		if (read.attempt > 0 || read.fromEnd || read.quiet || collected.length === 0) return;
		this.#fromEnd = false;
		this.items = stillListed([...collected]);
		this.#landedTotal = known.total;
		this.offset = began;
		this.#standAlone(false);
		this.#show(query, began);
		this.loaded = this.items.length;
		this.total = known.total - (collected.length - this.items.length);
		this.totalBytes = known.totalBytes;
		this.complete = known.complete;
		this.problems = known.problems;
		this.username = known.username;
		this.loading = false;
		this.filling = true;
	}

	#endOf(start: PageStart): number {
		return 'last' in start ? this.total : 'endingAt' in start ? start.endingAt : -1;
	}

	#holdsBack(options: { quiet?: boolean }): boolean {
		if (!options.quiet || !this.loading) return false;
		this.#quietOwed = true;
		return true;
	}

	#payOwed(query: WallQuery, options: { quiet?: boolean }): void {
		if (!this.#quietOwed || options.quiet || this.failed !== null) return;
		this.#quietOwed = false;
		void this.loadAt(query, { at: this.offset }, { quiet: true });
	}

	#shortfall(collected: readonly GridItem[], fromEnd: boolean): number {
		if (collected.length === 0) {
			const aspect = Math.min(averageAspect(this.items), FIRST_ASK_ASPECT);
			return this.#estimateFor(this.pageRows, aspect);
		}

		const laid = (fromEnd ? fillRowsFromEnd : fillRows)(collected, {
			containerWidth: this.containerWidth,
			targetHeight: this.rowHeight,
			gutter: this.gutter,
			rows: this.pageRows
		});
		if (laid.full) return 0;

		const missing = Math.max(1, this.pageRows - laid.rows.filter((row) => row.filled).length);
		return itemsToFill(missing, {
			containerWidth: this.containerWidth,
			rowHeight: this.rowHeight,
			averageAspect: averageAspect(collected)
		});
	}

	#stillWanted(
		collected: readonly GridItem[],
		began: number,
		known: { total: number; complete: boolean },
		fromEnd: boolean
	): number {
		const short = this.#shortfall(collected, fromEnd);
		const rest = known.total - began - collected.length;
		if (short > 0 || fromEnd || !known.complete || rest <= 0) return short;
		const row = itemsToFill(1, {
			containerWidth: this.containerWidth,
			rowHeight: this.rowHeight,
			averageAspect: averageAspect(collected)
		});
		return rest <= row ? rest : 0;
	}

	#same(items: readonly GridItem[]): boolean {
		if (items.length !== this.items.length) return false;
		return items.every((fresh, index) => {
			const shown = this.items[index];
			return (
				shown !== undefined &&
				shown.id === fresh.id &&
				shown.favorite === fresh.favorite &&
				shown.rating === fresh.rating &&
				shown.concealed === fresh.concealed &&
				shown.thumb === fresh.thumb &&
				shown.art === fresh.art &&
				shown.preview === fresh.preview &&
				shown.shared === fresh.shared &&
				shown.restricted === fresh.restricted &&
				shown.shared_here === fresh.shared_here &&
				shown.restricted_here === fresh.restricted_here &&
				shown.guests_off === fresh.guests_off &&
				shown.hidden === fresh.hidden &&
				shown.width === fresh.width &&
				shown.height === fresh.height &&
				shown.duration_ms === fresh.duration_ms
			);
		});
	}

	forget(id: string): void {
		this.forgetMany([id]);
	}

	forgetMany(ids: Iterable<string>): void {
		const going = new Set(ids);
		const remaining = this.items.filter((item) => !going.has(item.id));
		const dropped = this.items.length - remaining.length;
		if (dropped === 0) return;
		if (going.has(this.items[0].id)) this.forgottenFirst ??= this.items[0].id;
		this.#keep(remaining);
		this.loaded = remaining.length;
		this.#fewer(dropped);
	}

	#fewer(files: number): void {
		this.total = Math.max(0, this.total - files);
		this.#landedTotal -= files;
		this.totalBytes = null;
	}
}
