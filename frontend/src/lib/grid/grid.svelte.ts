/* The grid's state, kept out of the component so it can be tested without a browser. */

import { api, type ApiPath } from '$lib/api/client';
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
import { layJoined, lowered, movedSeam, roomAbove } from './joined';
import { FAVORITED_ORDERS } from './sort-state.svelte';

/* LIVE: followed by lib/components/AssetGrid.svelte (the page on screen read again on the arrivals and library bells: catchUp) */

/** One row of a wall: a file, or a MOMENT of a file (Loops), as the server defines it. */
export type GridItem = components['schemas']['AssetSummary'] &
	Partial<
		Pick<
			components['schemas']['LoopSummary'],
			'asset_id' | 'still' | 'start_ms' | 'end_ms' | 'tags' | 'whole' | 'name'
		>
	>;

/**
 * The stretch a row names, for opening it, or nothing where the row IS its file: a loop cut as a
 * clip is the whole of itself, so it looks the same from Browse and from Loops.
 */
export function stretchOf(item: GridItem): { at?: number; until?: number } {
	if (item.whole === true) return {};
	return { at: item.start_ms, until: item.end_ms };
}

type AssetPage = Omit<components['schemas']['AssetPageResponse'], 'items'> & {
	items: GridItem[];
};

/** The size beside a page's total; absent and null are both "not said". */
function bytesOf(page: object): number | null {
	const said = (page as { total_bytes?: number | null }).total_bytes;
	return typeof said === 'number' ? said : null;
}
export type FilterProblem = components['schemas']['FilterProblem'];
/** The username a page was filtered to with `?username=`, in the words its chip draws. */
export type NarrowedToUsername = components['schemas']['NarrowedToUsername'];

/** Two rows of a wall to the screen of a phone on its side, whatever size a desk chose. */
const SIDEWAYS_ROW = 84;

/* Storage may throw either way; the fallback is a grid that forgets. */
const SIZE_KEY = 'sift.grid.rowHeight';

function rememberedSize(): SizeStep | null {
	const held = Number(readStored(SIZE_KEY));
	return SIZE_STEPS.find((step) => step === held) ?? null;
}

export function rememberSize(height: SizeStep): void {
	writeStored(SIZE_KEY, String(height));
}

/* How big the tiles are, for the whole application: the slider is on the bar above every screen. */
class GridSize {
	/** The chosen step, or null for "whatever fits the window", which is the shipped behaviour. */
	step = $state<SizeStep | null>(rememberedSize());

	set(next: SizeStep): void {
		this.step = next;
		rememberSize(next);
	}
}

export const gridSize = new GridSize();

/* The server's page ceiling, mirrored so a larger request is split, not read as the end. */
export const SERVER_PAGE_CAP = 200;

/** The most "select all" picks in one press; `ActionBar` states the cap. */
export const MOST_SELECTED = 1000;

/* How many times a page may go back for more; the bound stops a bad estimate looping. */
const MAX_FETCHES = 3;

/* A page is sized for portrait clips, never off its own answer, which would resize and re-read it. */
const PLANNED_ASPECT = 9 / 16;

/* The first ask allows for files this narrow: a top-up costs a round trip, a surplus only bytes. */
const FIRST_ASK_ASPECT = 3 / 4;

/* Orders a page may be continued under by naming its last row: the server's offer, copied. */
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

/* WHAT A WALL ASKS FOR: a repeated parameter means "all of these" (`bothNarrowings`). */
export type WallQuery = Record<string, string | readonly string[]>;

/* The width each shuffle's first page answered, by seed: sent back with the seed on every later
   ask, so files added meanwhile cannot reshuffle a walk. The oldest goes past `WIDTHS_KEPT`. */
const shuffleWidths = new Map<string, number>();
const WIDTHS_KEPT = 64;

/** The question with its shuffle's width, where an earlier page of the same shuffle said one. */
export function widened<Q extends Record<string, unknown>>(query: Q): Q {
	const seed = lastOf(query.seed as string | readonly string[] | undefined);
	if (lastOf(query.sort as string | readonly string[] | undefined) !== 'random' || !seed)
		return query;
	const width = shuffleWidths.get(seed);
	return width === undefined ? query : { ...query, shuffle_width: String(width) };
}

/** Keep the width a shuffle's page answered, the first time its seed is heard. */
export function heardWidth(query: WallQuery, answer: AssetPage): void {
	const seed = lastOf(query.seed);
	const width = answer.shuffle_width;
	if (lastOf(query.sort) !== 'random' || !seed || width == null || shuffleWidths.has(seed)) return;
	shuffleWidths.set(seed, width);
	if (shuffleWidths.size > WIDTHS_KEPT) {
		const oldest = shuffleWidths.keys().next().value;
		if (oldest !== undefined) shuffleWidths.delete(oldest);
	}
}

/** One read of a list, its shuffle's width sent and kept. */
export async function readList(
	source: RowSource,
	query: WallQuery,
	ask: Record<string, string | number>
): Promise<AssetPage> {
	const answer = await api.get<AssetPage>(source.path, { query: widened({ ...query, ...ask }) });
	heardWidth(query, answer);
	return answer;
}

/**
 * One block of a list from a global offset, through its source alone: a reader that outlives the
 * wall (a run played on past the page) holds the source and the question, never the wall.
 */
export async function readBlock(
	source: RowSource,
	query: WallQuery,
	offset: number,
	limit: number
): Promise<GridItem[]> {
	const asked = { offset, limit: Math.min(limit, SERVER_PAGE_CAP) };
	return (await readList(source, query, asked)).items;
}

/** Where one row sits in a list, or null; a failure is null too. */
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

/** Whether a wall with this query can continue from a row rather than from an offset. */
export function continuable(query: WallQuery): boolean {
	// A pinned wall or a photo set's own order cannot continue from a row (the server answers 422).
	if (flagged(lastOf(query.pinned_first)) || query.photo_set) return false;
	return CONTINUABLE.has(lastOf(query.sort) ?? 'newest');
}

/* Only fields naming things a file carries several of ever repeat. */
function lastOf(value: string | readonly string[] | undefined): string | undefined {
	return Array.isArray(value) ? value[value.length - 1] : (value as string | undefined);
}

/** Whether a query flag is on, in any of the spellings the server accepts as true. */
function flagged(value: string | undefined): boolean {
	return value !== undefined && value !== '' && value !== '0' && value !== 'false';
}

/**
 * Where a page is read from. Two read BACKWARDS: a page holds however many files fill its rows, so
 * the page before is found only by filling backwards from where this one starts.
 */
export type PageStart =
	/** From a known offset: the beginning, or a jump to a position. */
	| { at: number }
	/**
	 * From the file an address names, or, when it is gone, from `near` (see `NEAR` in `./anchor`).
	 */
	| { from: string; near?: number | null }
	/** Backwards, so the page ENDS just before this offset. Going back one page. */
	| { endingAt: number }
	/** Backwards from the end, so the last file in the library lands at the bottom of the screen. */
	| { last: true };

/** What a screen's own verbs may do to the wall they are pressed on. */
export interface WallHandle {
	forget: (id: string) => void;
	/** A row the wall holds, or one a pick of every match reached past it. */
	row: (id: string) => GridItem | undefined;
}

/**
 * Where a grid reads its rows from: `/assets`, or any list in its shape. `anchored` says the server
 * can turn a row's id into a position here, so `from` is never sent where it is ignored.
 */
export interface RowSource {
	/** A real endpoint of the schema, so a typo is a build error. */
	path: ApiPath;
	anchored: boolean;
	/** The orders this list understands, or null for the whole vocabulary. */
	sorts: readonly string[] | null;
	/** Orders only a wall that asks for them offers (`WALL_ONLY_ORDERS`), where `sorts` is null. */
	adds?: readonly string[];
	/** Orders left out because they would sort every row equal. */
	drops?: readonly string[];
	/**
	 * What an order is CALLED on this wall, where the file wall's word would name the wrong thing.
	 */
	says?: Readonly<Record<string, string>>;
	/** What a selection of everything in it is asked with beside the wall's own query, in the words
	 * `/assets` takes; absent for a list the server keeps no selection of. */
	kept?: Readonly<Record<string, string>>;
	/** Whether the query language reaches this list, or a sentence saying why not. */
	filterable: true | string;
	/**
	 * WHAT EVERY ROW'S FILE IS, in the query language, since the bar counts in the file language.
	 */
	files?: Readonly<Record<string, string>>;
	/**
	 * Whether each row draws a name under its tile; the line is part of its height
	 * (`CAPTION_HEIGHT`).
	 */
	captioned?: boolean;
	/** What the pager calls a row, where it is not a file. */
	noun?: string;
}

/** A wall of MOMENTS, for the Loops wall and the Loops tab of a tag, a person or a site. */
export const LOOP_SOURCE: RowSource = {
	path: '/loops',
	anchored: true,
	sorts: ['newest', 'oldest', 'edited', 'name_az', 'name_za', 'largest', 'smallest'],
	/* Named by what they order by here: when the mark was made, and its length. */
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

/** The library as Favorites reads it, with the two orders about when a heart was pressed. */
export const FAVORITES_SOURCE: RowSource = {
	...ASSET_SOURCE,
	adds: FAVORITED_ORDERS,
	drops: ['favorite'],
	files: { fav: 'yes' }
};

/** What the answers so far say about the whole list. */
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

/** A read's rows less the files a delete under way took off (`filesLeaving`). */
export function stillListed(items: GridItem[]): GridItem[] {
	if (filesLeaving.size === 0) return items;
	return items.filter((item) => !filesLeaving.has(item.asset_id ?? item.id));
}

/** A block's rows not already collected: a search by meaning can answer overlapping blocks. */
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

/**
 * One request of a fill. The anchor is for the FIRST request only; a forward top-up continues after
 * the last row held where the order allows: one index seek, however deep the page.
 */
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

/** How a page is read. */
interface ReadOptions {
	/** Nobody asked for it: the page stays as it is until the answer lands, and through a failure. */
	quiet?: boolean;
	/** Quiet, and reading the files before the page too rather than only the page again. */
	fetches?: boolean;
	/** Something was taken from this account: it lands whatever is open over the wall. */
	taken?: boolean;
}

const NOBODY: ReadonlySet<string> = new Set();

/* Where a page begins, which the answer says of one asked for by its first file. */
function beganAt(start: PageStart, answer?: AssetPage): number {
	if ('at' in start) return Math.max(0, start.at);
	return 'from' in start ? (answer?.offset ?? 0) : 0;
}

/** Everything loaded so far, and the layout over it. */
export class Grid {
	/** Where the rows come from. See `RowSource`; the default is the library itself. */
	readonly source: RowSource;

	constructor(source: RowSource = ASSET_SOURCE) {
		this.source = source;
	}

	items = $state<GridItem[]>([]);
	total = $state(0);
	/** The bytes of the files `total` counts, or null where not known. */
	totalBytes = $state<number | null>(null);
	loading = $state(false);
	failed = $state<string | null>(null);
	/** What was caught, for the problem line. */
	failure = $state<unknown>(null);

	/** The server's sentence for a search it refused whole, or null. */
	get refused(): string | null {
		return refusalIn(this.problems);
	}

	/** Nothing to draw, and no delete under way that took the rows off while more are counted: the
	 *  wall reads again as soon as that delete is a task, so until then it is not called empty. */
	get nothingToDraw(): boolean {
		if (this.items.length > 0 || this.loading) return false;
		return !(this.total > 0 && filesLeaving.size > 0);
	}

	/** How many files the page on screen is actually drawing. The pager's range reads off it. */
	loaded = $state(0);

	/** Where the page on screen begins: held, since a page has no number. */
	offset = $state(0);

	/** The page's first file, taken off before a delete was answered: a re-read anchored on the next
	 *  one would count a refused file as newer than the page. */
	forgottenFirst: string | undefined;

	/** Whether the page was asked for from the wall's own start, so newer files come in over it. */
	fromStart = $state(false);

	/** Who is looking at this wall. With nobody, a read again lands as it comes. */
	reader: WallReader | null = null;

	/** The files that just came in, for the tiles drawn for them; not state, so read as they mount. */
	cameIn = NOBODY;

	/**
	 * Which page is on screen; the wall's entrance is keyed on it, so a catch-up never replays it.
	 */
	showing = $state<string | null>(null);

	/** Whether a request for this grid is out, however asked: `loading` a quiet catch-up leaves alone. */
	reading = $state(false);

	/** Whether the page on screen is its first block, the rows that top it up still on their way. */
	filling = $state(false);

	#said = { offset: 0, shown: 0, total: 0 };

	/** What the pager says: the page as it last landed whole, never a number it takes back. */
	readonly said = $derived.by(() => {
		const now = { offset: this.offset, shown: this.wall.tiles.length, total: this.total };
		if (!this.loading && !this.filling) this.#said = now;
		return this.#said;
	});

	/* The total when the page last landed, which says how many files a read again has to reach past. */
	#landedTotal = 0;

	/** One screenful of the grid area; the row height and page size come off this and the width. */
	screenHeight = $state(0);

	/* False only when a search by meaning stopped before filling the page. */
	complete = $state(true);
	/** Filters whose value could not be read; each matches nothing. */
	problems = $state<FilterProblem[]>([]);
	/** The username this page is filtered to, as the server named it, for the bar's chip. */
	username = $state<NarrowedToUsername | null>(null);

	/* Which query the answers coming back belong to, so an older one cannot overwrite the grid. */
	#generation = 0;
	#quietOwed = false;
	/* The question the wall is showing, and every file that has left the page under it. */
	#about = '';
	#left = new Set<string>();
	/* What `ask` was last asked, which tells a new page size from a new question. */
	#askedFor: string | null = null;
	#askedFrom: PageStart | null = null;

	containerWidth = $state(0);
	/**
	 * Null until somebody moves the size control: a window onto `gridSize`, so every grid follows
	 * the slider. Not the account's: a late server value would lay the grid out twice.
	 */
	get sizeOverride(): number | null {
		return gridSize.step;
	}

	set sizeOverride(next: number | null) {
		if (next === null) return;
		gridSize.set(next as SizeStep);
	}

	gutter = GRID_GUTTER;

	/**
	 * Whether the screen asked for files a product gave up on, so each row's line is laid out
	 * early.
	 */
	leftOutAsked = $state(false);

	/* The typed `left_out:` is free text the client may not take apart, so the rows say it. */
	readonly #rowsSayWhy = $derived(this.items.some((item) => Boolean(item.left_out)));

	/**
	 * The line under every row's tiles: a wall of moments, or rows saying why they were left out.
	 */
	get caption(): number {
		return this.source.captioned || this.leftOutAsked || this.#rowsSayWhy ? CAPTION_HEIGHT : 0;
	}

	/** True while the page on screen was filled BACKWARDS. Declared before `filled`, which reads it. */
	#fromEnd = $state(false);

	/** Whether pages are joined into one scroll (`./joined`), a phone's wall, rather than turned. */
	joins = $state(false);
	/** The first file laid downwards; the ones before it are laid upwards from it. */
	seam = $state(0);
	/** Turned: the last file kept drawn past a page's own rows, for somebody further down it. */
	#until = $state<string | null>(null);
	/** Joined: the room kept over the first row held, for the files before it. */
	above = $state(0);
	/** Joined: the list has said it holds no more files, whatever its total. */
	ended = $state(false);

	/** The height the size control asked for, before it is made to divide the screen evenly. */
	readonly targetRowHeight = $derived(
		phoneWidth.sideways ? SIDEWAYS_ROW : rowHeightFor(gridSize.step, this.containerWidth)
	);

	/** The chosen size nudged to divide one screenful into whole rows (`snapRowHeight`). */
	readonly rowHeight = $derived(
		this.joins
			? this.targetRowHeight
			: snapRowHeight(this.targetRowHeight, this.screenHeight, this.gutter, this.caption)
	);

	/** How many whole rows one screenful holds, a captioned row counted with its line. */
	readonly rowsPerScreen = $derived(
		rowsThatFit(this.screenHeight, this.rowHeight + this.caption, this.gutter)
	);

	/** Rows in one PAGE: whole screenfuls, fewer where `MAX_FETCHES` could not fill it. */
	readonly pageRows = $derived.by(() => {
		const perScreen = this.rowsPerScreen;
		for (let screens = PAGE_SCREENS; screens > 1; screens -= 1) {
			if (this.#estimateFor(perScreen * screens, PLANNED_ASPECT) <= SERVER_PAGE_CAP * MAX_FETCHES) {
				return perScreen * screens;
			}
		}
		return perScreen;
	});

	/**
	 * The page laid out in exactly `pageRows` complete rows; files fetched past them are the next
	 * page's. One row left at the end of the list is drawn here, never as a page of its own.
	 */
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

	/** One flat list, so a tile changing row is moved, not rebuilt (`wallOf`). */
	readonly wall = $derived(lowered(wallOf(this.rows, this.gutter, this.caption), this.above));

	/** Whether the last file held is the last there is. Derived, so a total that grows lays nothing out. */
	readonly atTheEnd = $derived(
		this.ended || !this.complete || this.offset + this.items.length >= this.total
	);

	/** Where the NEXT page begins: this page's surplus is its first row. */
	readonly nextOffset = $derived(this.offset + this.filled.used);

	readonly byId = $derived(new Map(this.items.map((item) => [item.id, item])));

	/** The server's heart and stars for one item, so a re-render does not draw the old ones. */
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

		/* A row the screen is not about any more leaves (a heart taken off on Favorites). */
		if (!stillBelongs) return;
		const updated = this.byId.get(id);
		if (updated && !stillBelongs(updated)) {
			this.#keep(this.items.filter((item) => item.id !== id));
			this.#fewer(1);
		}
	}

	/** The same wall with other rows, its seam where it was. */
	#keep(items: GridItem[]): void {
		this.#noteLeft(items);
		this.seam = movedSeam(this.items, this.seam, items);
		this.items = items;
	}

	/* The files held that the next rows leave out: one that comes back is not a new one. */
	#noteLeft(next: readonly GridItem[]): void {
		const stay = new Set(next.map((item) => item.id));
		for (const { id } of this.items) if (!stay.has(id)) this.#left.add(id);
	}

	/* A page landed on its own; joined, with room over it for the files before it. */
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

	/** Joined: about how tall the files before the first one held are. */
	roomAbove(): number {
		const row = this.rowHeight + this.caption + this.gutter;
		return roomAbove(this.offset, this.rows, row, this.screenHeight);
	}

	/** How many files one more page is, at the shapes in hand. */
	get pageSize(): number {
		return Math.min(SERVER_PAGE_CAP, this.#estimateFor(this.pageRows, averageAspect(this.items)));
	}

	/** Roughly how many files it takes to fill this many rows, at the geometry on screen now. */
	#estimateFor(rows: number, aspect: number): number {
		return itemsToFill(rows, {
			containerWidth: this.containerWidth,
			rowHeight: this.rowHeight,
			averageAspect: aspect
		});
	}

	/* Letting a failure through: select all must not take a failed request as the end. */
	async #block(query: WallQuery, offset: number, limit: number): Promise<GridItem[]> {
		return readBlock(this.source, query, offset, limit);
	}

	/** Every ROW this query matches, up to `MOST_SELECTED`; throws rather than answer short. */
	async everyRow(query: WallQuery): Promise<GridItem[]> {
		const rows: GridItem[] = [];
		// One block past the count tells an exact multiple of the page size from a list that goes
		// on.
		const most = Math.min(this.total + SERVER_PAGE_CAP, MOST_SELECTED);
		for (let at = 0; at < most; at += SERVER_PAGE_CAP) {
			const block = await this.#block(query, at, Math.min(SERVER_PAGE_CAP, MOST_SELECTED - at));
			for (const one of block) rows.push(one);
			if (block.length < SERVER_PAGE_CAP) break;
		}
		return rows.slice(0, MOST_SELECTED);
	}

	/** A page somebody asked for has landed: where it begins, and what the wall is now showing. */
	#show(query: WallQuery, offset: number): void {
		const about = JSON.stringify(query);
		if (about !== this.#about) this.#left.clear();
		this.#about = about;
		this.fromStart = offset === 0;
		this.showing = `${about}\n${offset}`;
	}

	/** Where one row sits in this query, or null (a wall of moments answers null). */
	async positionOf(query: WallQuery, id: string): Promise<number | null> {
		return positionIn(this.source, query, id);
	}

	/**
	 * The page at `start` of this question. Asked again with neither changed, only the size of a page
	 * has: the page on screen is fitted to it. Null where nothing is read, so the pager that leaves
	 * with an empty or failed answer cannot ask for the answer that brings it back.
	 */
	ask(question: string, query: WallQuery, start: PageStart): Promise<void> | null {
		const sizeOnly = question === this.#askedFor && start === this.#askedFrom;
		this.#askedFor = question;
		this.#askedFrom = start;
		if (!sizeOnly) return this.loadAt(query, start);
		const nothing = this.total === 0 && this.items.length === 0;
		return nothing ? null : this.#refit(query, start);
	}

	/* A read on its way takes the new size; only a page grown past what it holds is read. */
	async #refit(query: WallQuery, start: PageStart): Promise<void> {
		if (this.reading) return;
		const held = { total: this.total, complete: this.complete };
		if (this.#stillWanted(this.items, this.offset, held, this.#fromEnd) <= 0) return;
		const again = this.#fromEnd && !this.joins ? start : { at: this.offset };
		await this.loadAt(query, again, { quiet: true });
	}

	/* The page on its way, asked for as it was. */
	#out: () => Promise<void> = () => Promise.resolve();

	/** Ask again for the page on its way: the answer coming may be from before something was taken. */
	async askAgain(): Promise<void> {
		if (this.reading) await this.#out();
	}

	/** Read the page showing again, quietly; with something `taken`, one on its way is asked again. */
	reread(query: WallQuery, taken: boolean): Promise<void> {
		if (taken && this.reading) return this.askAgain();
		return this.loadAt(query, { at: this.offset }, { quiet: true });
	}

	/* How many files a read again reaches past. Joined pages are read as one, so a change moves
	   nobody back to the first of them; a turned page is read as far as it must stay drawn. */
	#spanOf(start: PageStart, { quiet }: ReadOptions): number {
		if (!quiet) return 0;
		if (this.joins) return this.items.length;
		const row = this.#keptRow();
		if (row < 0) return 0;
		const drawn = this.rows.slice(0, row + 1).reduce((sum, one) => sum + one.tiles.length, 0);
		return drawn + ('at' in start ? Math.max(0, this.offset - start.at) : 0);
	}

	/* The last row that must stay drawn as files come in: the whole page while something is picked, a
	   page's worth under somebody further down it, and none at the top, where the page keeps its size. */
	#keptRow(): number {
		if (!this.reader) return -1;
		if (this.reader.picking()) return this.rows.length - 1;
		const row = this.reader.row();
		return row === 0 ? -1 : Math.min(this.rows.length - 1, row + this.pageRows);
	}

	/* A span with the files the list has gained at or past where it begins, which push it on. */
	#pushedOn(span: number, began: number, total: number): number {
		if (span === 0 || (this.joins && !this.reader?.picking())) return span;
		const above = Math.max(0, began - this.offset);
		return span + Math.max(0, total - this.#landedTotal - above);
	}

	/** Load the page that begins here; the generation check keeps an older answer from landing. */
	async loadAt(query: WallQuery, start: PageStart, options: ReadOptions = {}): Promise<void> {
		// A catch-up nobody asked for never replaces a page somebody did: it waits for that page.
		if (this.#holdsBack(options)) return;
		const generation = ++this.#generation;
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

				// Backwards, the block just before what is held, clamped: the first can be short.
				const size = Math.min(wanted, SERVER_PAGE_CAP);
				const at = fromEnd
					? Math.max(0, endAt - collected.length - size)
					: began + collected.length;

				const asked = askFor(query, start, { attempt, fromEnd, size, at }, collected);

				const answer = await api.get<AssetPage>(this.source.path, { query: widened(asked) });
				if (generation !== this.#generation) return;
				heardWidth(query, answer);

				known = knownFrom(answer);
				if (attempt === 0) {
					began = beganAt(start, answer);
					span = this.#pushedOn(span, began, known.total);
				}
				/* Said as each answer lands, so it never describes the last question. */
				this.total = known.total;
				this.totalBytes = known.totalBytes;
				takeFresh(answer.items, taken, collected, fromEnd);

				// A short answer from the SERVER is the end; a full block of duplicates is not.
				if (answer.items.length < size) break;
				if (fromEnd && at === 0) break;
				this.#drawFirst({ attempt, fromEnd, quiet: options.quiet }, query, collected, began, known);
			}

			if (generation !== this.#generation) return;

			// A page past the end, reached by a file that is gone: `near` can be the list's length.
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
				// Kept by seed as each page arrives (`heardWidth`), not on the pages put together.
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

	/*
	 * Whether an answer's new files wait: tiles may not be put in now, or it fell short of what must
	 * stay drawn. The rest of what it says is taken.
	 */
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

	/*
	 * Back to the last page when an anchor lands past the end; a count of 0 there may be windowed.
	 */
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

	/* Reading backwards, the surplus sits at the FRONT (`skipped`). */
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

	/* A quiet load that failed leaves the screen as it was. */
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
		/*
		 * Nothing changed, so change nothing: a new equal array would redraw every tile. The total
		 * is taken, not compared; the offset is not compared either.
		 */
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

	/* Where somebody is on the wall as a read again lands, and what tells them it has. */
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
			// A joined wall puts its own scroll right (`JoinedWall`).
			const by = row === 0 || this.joins ? 0 : movedBy(were, this.wall.tiles);
			const fresh = files.filter((item) => !this.#left.has(item.id));
			reader.cameIn(fresh.length, by);
		};
		return { row, landed };
	}

	/* The files of a read again, laid so the rows looked at stay as they are. */
	#comeIn(row: number, items: GridItem[]): void {
		// A joined wall read from further down keeps the seam it has.
		if (this.joins && (row > 0 || this.offset > 0)) return this.#keep(items);
		const page = { items: this.items, rows: this.rows, seam: this.seam };
		this.#noteLeft(items);
		this.#until = lastKept(page, this.#keptRow(), items);
		this.seam = seamFor(page, row, items);
		this.items = items;
	}

	/* The first block on screen before its top-up is read. */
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

	/* `last` ends at the end of the library, a page back where this page begins. */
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

	/** How many more files this page needs, estimated from the shapes in hand. */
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

	/* What the page still needs, or the files after it when they are a row or less. */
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

	/* The same files, in order, saying the same things, the picture included; not the total. */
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

	/* The optimistic echo of a delete; the next load reconciles. */
	forget(id: string): void {
		this.forgetMany([id]);
	}

	/** Several rows off in one update, however many: a selection leaves at once. */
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
