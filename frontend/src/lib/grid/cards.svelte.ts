/*
 * Paging a wall of uniform cards, or rows, by whole rows: the count is arithmetic from a MEASURED
 * card, shared by every wall that pages, never a typed-in size.
 */

import { untrack } from 'svelte';

import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { Anchor, PageAsk } from './anchor';
import { cardsIn, joinCards } from './joined-cards.svelte';
import { PAGE_SCREENS } from './justify';

/** The kernel's ceiling. */
const SERVER_PAGE_CAP = 200;

interface Measurement {
	areaWidth: number;
	areaHeight: number;
	cardWidth: number;
	cardHeight: number;
	gap: number;
}

/*
 * What each wall measured, kept for the session, keyed by the wall, so a second visit asks at the
 * right size. Never persisted: it would outlive the stylesheet that produced it.
 */
const remembered = new Map<string, Measurement>();

export function forgetMeasurements(): void {
	remembered.clear();
}

export interface Page<T> {
	rows: T[];
	total: number;
	offset: number;
}

export interface Filled<A, T> extends Page<T> {
	answer: A | null;
}

interface Served {
	question: string;
	offset: number;
	size: number;
	count: number;
	total: number;
}

/** A remainder already on its way, which a second resize waits for. */
interface Pending {
	question: string;
	from: number;
	upTo: number;
	answer: Promise<unknown>;
}

/** The AREA decides how many rows to fetch; one CARD says how big a card is. */
export class CardPaging {
	#fallback: number;

	#areaWidth = $state(0);
	#areaHeight = $state(0);

	#cardWidth = $state(0);
	#cardHeight = $state(0);
	#gap = $state(0);

	#everRead = false;

	/** Not a page number. See `Pager`. */
	offset = $state(0);

	/**
	 * The row the FIRST page of a visit starts AT, resolved by the server; cleared on any other
	 * ask.
	 */
	anchor = $state<string | null>(null);

	/** The anchored row's offset, read by the server only when the row is gone (`NEAR`). */
	near: number | null = null;

	#wall: string | null;

	#served: Served | null = null;

	#joinable: boolean;

	/** How many rows a joined wall holds, over a page; nought where it turns pages. */
	#held = $state(0);

	/* The rows before the first one held are being joined, so what is held stays. */
	#over = false;

	/* The rows could not be joined, so the place and the size asked for went back to what is held. */
	#wentBack = false;

	#busy = false;

	/** A page asked for is on its way, and is shown from its first row when it lands. */
	arriving = true;

	/** Goes up as each answer's rows are written. */
	landings = $state(0);

	/** What a joined wall shows of what it holds, for the line that says it. */
	range = $state({ offset: 0, shown: 0 });

	/** The way the rows could not be joined; asked again as the scroll rests, or by a press. */
	failed = $state<'before' | 'after' | null>(null);

	/** Told the position of the top row once a scroll has rested. */
	rested: (position: number) => void = () => {};

	/** Whether the pages are one scroll: a phone's, on a wall that asked for it. */
	get joins(): boolean {
		return this.#joinable && phoneWidth.yes;
	}

	/**
	 * Which page is on screen; a re-read at the same place keeps it, so the entrance does not
	 * replay.
	 */
	showing = $state<string | null>(null);

	#serve(served: Served, joined = false): void {
		this.#served = served;
		if (this.joins) this.#held = served.size;
		if (!joined) this.showing = `${served.question}\n${served.offset}`;
	}

	/** Hold the page before or after as well. False when there is none, or a read is under way. */
	join(way: 'before' | 'after'): boolean {
		const served = this.#served;
		if (!this.joins || this.#busy || this.arriving || this.failed || !served) return false;
		if (served.offset !== this.offset || served.size !== this.size) return false;
		if (way === 'after') {
			if (served.offset + served.count >= served.total) return false;
			this.#held = served.count + this.#page;
			return true;
		}
		const by = Math.min(this.offset, this.#page);
		if (by === 0) return false;
		this.#over = true;
		this.#held = served.count + by;
		this.offset -= by;
		return true;
	}

	again(): void {
		this.failed = null;
	}

	saw(offset: number, shown: number): void {
		if (offset !== this.range.offset || shown !== this.range.shown) this.range = { offset, shown };
	}

	/** What the pager says: the rows on screen, or the page that is. */
	said(shown: number): { joined: boolean; offset: number; shown: number } {
		return this.joins && this.range.shown > 0
			? { joined: true, ...this.range }
			: { joined: this.joins, offset: this.place, shown };
	}

	/* What is held is let go for a page from somewhere else. */
	#start(): void {
		[this.#over, this.arriving, this.failed] = [false, true, null];
		if (this.#held !== 0) this.#held = 0;
	}

	/** The page whose rows are on screen, written with them. */
	#drawn = $state<{ question: string; offset: number } | null>(null);

	/**
	 * What was asked for and is not on screen yet: another list, another page of this one, or
	 * nothing. A re-read of the same place is neither, so its rows stay.
	 */
	turning(question: string): 'list' | 'page' | null {
		if (this.#drawn === null) return null;
		if (this.#drawn.question !== question) return 'list';
		return this.#drawn.offset === this.place ? null : 'page';
	}

	#pending: Pending | null = null;

	#ticket = 0;

	#landed: number | null = null;

	constructor(fallback: number, wall: string | null = null, joinable = false) {
		this.#fallback = fallback;
		this.#joinable = joinable;
		this.#wall = wall;
		const known = wall === null ? undefined : remembered.get(wall);
		if (known) {
			this.#areaWidth = known.areaWidth;
			this.#areaHeight = known.areaHeight;
			this.#cardWidth = known.cardWidth;
			this.#cardHeight = known.cardHeight;
			this.#gap = known.gap;
			/* A real measurement stands; the attachment's read is a frame old. */
			this.#everRead = true;
		}
	}

	#remember(): void {
		if (this.#wall === null) return;
		if (this.#areaWidth <= 0 || this.#areaHeight <= 0) return;
		if (this.#cardWidth <= 0 || this.#cardHeight <= 0) return;
		remembered.set(this.#wall, {
			areaWidth: this.#areaWidth,
			areaHeight: this.#areaHeight,
			cardWidth: this.#cardWidth,
			cardHeight: this.#cardHeight,
			gap: this.#gap
		});
	}

	/**
	 * The page on screen, asking only for what the rows held do not cover: on a resize alone, cut
	 * to size or ask for the remainder; anything else asks for the whole page. An overtaken answer
	 * is null.
	 */
	async fill<A, T>(
		question: string,
		held: () => readonly T[],
		ask: (query: PageAsk) => Promise<A>,
		read: (answer: A) => Page<T>
	): Promise<Filled<A, T> | null> {
		const ticket = ++this.#ticket;
		/* UNTRACKED: the rows handed in are what the calling effect writes, or it would loop. */
		const have = untrack(() => held().slice());
		const how = this.#how(question, have.length);
		const [size, offset, served] = [this.size, this.offset, this.#served];
		if (how === 'held' && served) return { rows: have, total: served.total, offset, answer: null };
		this.#busy = true;

		try {
			const now = { question, have, size, offset, ticket };
			if (served && (how === 'over' || how === 'under' || how === 'cut')) {
				const part = await (how === 'over'
					? this.#joinOver({ ...now, served }, ask, read)
					: this.#topUp({ ...now, total: served.total }, ask, read));
				if (part !== undefined) return part;
			}
			return await this.#readWhole({ question, size, ticket }, ask, read);
		} catch (error) {
			if (ticket !== this.#ticket) return null;
			this.#pending = null;
			const kept = this.#keep(how, have);
			if (kept) return kept;
			this.#served = null;
			throw error;
		} finally {
			if (ticket === this.#ticket) this.#busy = false;
		}
	}

	/** What a fill has to read: nothing past what is held, the rows over or under it, or a page. */
	#how(question: string, count: number): 'held' | 'over' | 'under' | 'cut' | 'whole' {
		const [landed, over, back, joins] = [this.#landed, this.#over, this.#wentBack, this.joins];
		[this.#landed, this.#over, this.#wentBack] = [null, false, false];
		const served = this.#served;
		if (served === null || served.question !== question) {
			if (joins) this.#start();
			return 'whole';
		}
		if (joins && back) return 'held';
		if (over) return 'over';
		if (this.anchor !== null || served.offset !== this.offset) {
			if (joins) this.#start();
			return 'whole';
		}
		if (served.count !== count) return 'whole';
		if (served.size !== this.size) return joins && this.size > served.size ? 'under' : 'cut';
		return landed === this.offset ? 'held' : 'whole';
	}

	/** Rows that could not be joined leave the ones held, and the wall says so. */
	#keep<T>(how: string, have: T[]): Filled<never, T> | null {
		const served = this.#served;
		if ((how !== 'over' && how !== 'under') || !served) return null;
		this.failed = how === 'over' ? 'before' : 'after';
		[this.#held, this.offset, this.#wentBack] = [served.size, served.offset, true];
		return { rows: have, total: served.total, offset: served.offset, answer: null };
	}

	async #readWhole<A, T>(
		now: { question: string; size: number; ticket: number },
		ask: (query: PageAsk) => Promise<A>,
		read: (answer: A) => Page<T>
	): Promise<Filled<A, T> | null> {
		const { question, size, ticket } = now;
		const answer = await ask(this.query);
		if (ticket !== this.#ticket) return null;
		const within = await this.#within(
			{ page: read(answer), answer },
			Math.min(size, SERVER_PAGE_CAP),
			ticket,
			ask,
			read
		);
		if (within === null) return null;
		let page = within.page;
		if (size > SERVER_PAGE_CAP) {
			page = await this.#whole(page, size, ask, read);
			if (ticket !== this.#ticket) return null;
		}
		this.#serve({
			question,
			offset: page.offset,
			size,
			count: page.rows.length,
			total: page.total
		});
		return { ...page, answer: within.answer };
	}

	/** The rows before the first one held, over it; undefined where the list has moved meanwhile. */
	async #joinOver<A, T>(
		now: {
			question: string;
			have: readonly T[];
			size: number;
			offset: number;
			served: Served;
			ticket: number;
		},
		ask: (query: PageAsk) => Promise<A>,
		read: (answer: A) => Page<T>
	): Promise<Filled<A, T> | null | undefined> {
		const { question, have, size, offset, served, ticket } = now;
		const wanted = served.offset - offset;
		const answer = await ask({ limit: wanted, offset });
		if (ticket !== this.#ticket) return null;
		const more = read(answer);
		if (more.offset !== offset || more.rows.length !== wanted || more.total !== served.total)
			return undefined;
		const rows = [...more.rows, ...have];
		this.#serve({ question, offset, size, count: rows.length, total: more.total }, true);
		return { rows, total: more.total, offset, answer };
	}

	/** The rest of a page longer than the server answers in one. */
	async #whole<A, T>(
		first: Page<T>,
		size: number,
		ask: (query: PageAsk) => Promise<A>,
		read: (answer: A) => Page<T>
	): Promise<Page<T>> {
		let page = first;
		while (page.rows.length < size && page.rows.length > 0) {
			const offset = page.offset + page.rows.length;
			if (offset >= page.total) break;
			const limit = Math.min(SERVER_PAGE_CAP, size - page.rows.length);
			const more = read(await ask({ limit, offset }));
			if (more.rows.length === 0) break;
			page = { ...page, rows: [...page.rows, ...more.rows] };
		}
		return page;
	}

	async #topUp<A, T>(
		now: {
			question: string;
			have: readonly T[];
			size: number;
			offset: number;
			total: number;
			ticket: number;
		},
		ask: (query: PageAsk) => Promise<A>,
		read: (answer: A) => Page<T>
	): Promise<Filled<A, T> | null | undefined> {
		const { question, have, size, offset, total, ticket } = now;
		if (size <= have.length || offset + have.length >= total) {
			const rows = have.slice(0, size);
			this.#serve({ question, offset, size, count: rows.length, total });
			return { rows, total, offset, answer: null };
		}
		const from = offset + have.length;
		const upTo = offset + size;
		let pending = this.#pending;
		if (
			pending === null ||
			pending.question !== question ||
			pending.from !== from ||
			pending.upTo < upTo
		) {
			pending = { question, from, upTo, answer: ask({ limit: upTo - from, offset: from }) };
			this.#pending = pending;
		}
		const answer = (await pending.answer) as A;
		if (ticket !== this.#ticket) return null;
		this.#pending = null;
		const more = read(answer);
		// The list moved under the held rows, so the page is read whole.
		if (more.offset === from) {
			const rows = [...have, ...more.rows].slice(0, size);
			this.#serve({ question, offset, size, count: rows.length, total: more.total });
			return { rows, total: more.total, offset, answer };
		}
		return undefined;
	}

	/**
	 * A page past the end of the list, stepped back to the new last page: answering the last card
	 * on the last page empties it. Each step moves nearer the front, so it cannot loop.
	 */
	async #within<A, T>(
		first: { page: Page<T>; answer: A },
		size: number,
		ticket: number,
		ask: (query: PageAsk) => Promise<A>,
		read: (answer: A) => Page<T>
	): Promise<{ page: Page<T>; answer: A } | null> {
		let at = first;
		while (at.page.rows.length === 0 && at.page.offset > 0) {
			const past = at.page.offset;
			let total = at.page.total;
			/*
			 * A ZERO HERE IS NOT A COUNT: a windowed count over no rows; the front's count is real.
			 */
			if (total <= 0) {
				const front = await ask({ limit: size, offset: 0 });
				if (ticket !== this.#ticket) return null;
				at = { page: read(front), answer: front };
				total = at.page.total;
				if (total <= size) return at;
			}
			const back = Math.floor((total - 1) / size) * size;
			if (back >= past) break;
			const answer = await ask({ limit: size, offset: back });
			if (ticket !== this.#ticket) return null;
			at = { page: read(answer), answer };
		}
		return at;
	}

	/** `from` on arrival, `offset` ever after, never both. */
	get query(): PageAsk {
		const limit = Math.min(this.size, SERVER_PAGE_CAP);
		if (this.anchor === null) return { limit, offset: this.offset };
		return this.near === null
			? { limit, from: this.anchor }
			: { limit, from: this.anchor, near: this.near };
	}

	/**
	 * Say where the page just drawn begins, so the next `fill` answers from the rows held rather
	 * than asking again. Call it in the SAME synchronous turn as writing the rows.
	 */
	land(at: number): void {
		this.landings += 1;
		this.anchor = null;
		this.near = null;
		this.#landed = at;
		if (this.#served) this.#drawn = { question: this.#served.question, offset: at };
		if (at !== this.offset) {
			this.offset = at;
			return;
		}
		/* Nothing moved, so only this turn's own writes re-ask; a later re-read must ask. */
		queueMicrotask(() => {
			if (this.#landed === at && this.offset === at) this.#landed = null;
		});
	}

	/** Where the pager reads from: the anchored row's last place until its page lands. */
	get place(): number {
		return this.anchor !== null && this.near !== null ? this.near : this.offset;
	}

	arrive(anchor: Anchor | null): void {
		this.anchor = anchor?.from ?? null;
		this.near = anchor?.near ?? null;
		this.#landed = null;
		this.offset = 0;
	}

	/** Called when the question changes, or the old anchor would apply to the new one. */
	forget(): void {
		this.anchor = null;
		this.near = null;
	}

	/** A different list starts at its top. True when the offset moved. */
	restart(): boolean {
		this.anchor = null;
		this.near = null;
		this.#landed = null;
		if (this.offset === 0) return false;
		this.offset = 0;
		return true;
	}

	// `auto-fill` costs a card plus one gap, one given back, as in `justify.ts`.
	#perRow = $derived(
		this.#cardWidth <= 0
			? 1
			: Math.max(1, Math.floor((this.#areaWidth + this.#gap) / (this.#cardWidth + this.#gap)))
	);

	/** Whole rows times `PAGE_SCREENS`; the fallback until measured, never zero. */
	#page = $derived.by(() => {
		if (this.#areaWidth <= 0 || this.#areaHeight <= 0) return this.#fallback;
		if (this.#cardWidth <= 0 || this.#cardHeight <= 0) return this.#fallback;

		const rows = Math.max(
			1,
			Math.floor((this.#areaHeight + this.#gap) / (this.#cardHeight + this.#gap))
		);

		return Math.min(SERVER_PAGE_CAP, this.#perRow * rows * PAGE_SCREENS);
	});

	/** How many rows to hold: a page, or all that a joined wall has come to. */
	readonly size = $derived(this.joins ? Math.max(this.#page, this.#held) : this.#page);

	/** Attach to the element holding the cards; it finds its scrolling box, observed for size. */
	cards = (element: HTMLElement): (() => void) => {
		const area = scrollParent(element);

		const read = () => {
			const style = getComputedStyle(element);
			// `rowGap` is `normal` on a non-grid container, which parses to NaN.
			const rowGap = parseFloat(style.rowGap);
			this.#gap = Number.isFinite(rowGap) ? rowGap : 0;

			/*
			 * ZERO IS NOT A MEASUREMENT: a wall unmounted while it loads reports nothing, and
			 * taking it would refetch in a loop.
			 */
			const box = area.getBoundingClientRect();
			if (area.clientWidth > 0) this.#areaWidth = area.clientWidth;
			if (box.height > 0) this.#areaHeight = box.height;

			const card = cardsIn(element)[0];
			if (!card) return;
			const shape = card.getBoundingClientRect();
			if (shape.width > 0) this.#cardWidth = shape.width;
			if (shape.height > 0) this.#cardHeight = shape.height;
			this.#remember();
		};

		/*
		 * The synchronous read happens ONCE, ever: on a remount it measures the frame without the
		 * wall and comes out short, and the page size would oscillate. jsdom's observer never
		 * delivers.
		 */
		if (!this.#everRead) {
			this.#everRead = true;
			read();
		}
		const leave = this.joins ? joinCards(element, area, this) : () => {};
		if (typeof ResizeObserver === 'undefined') return leave;
		const observer = new ResizeObserver(read);
		observer.observe(element);
		observer.observe(area);
		return () => {
			observer.disconnect();
			leave();
		};
	};

	goTo(offset: number, total = this.#served?.total ?? 0): void {
		// Turning a page stops the address's anchor applying.
		this.anchor = null;
		this.near = null;
		this.#landed = null;
		const to = Math.max(0, Math.min(offset, Math.max(0, total - 1)));
		if (!this.joins) {
			this.offset = to;
			return;
		}
		const was = [this.offset, this.size];
		this.#start();
		/* A row's first card, so rows joined over it leave every card in its column. */
		this.offset = to - (to % this.#perRow);
		// The rows asked for are the rows held, so no answer is coming to show them.
		if (was[0] === this.offset && was[1] === this.size) this.landings += 1;
	}

	step(direction: 1 | -1, total: number): void {
		this.goTo(this.place + direction * this.size, total);
	}

	/** The last whole multiple of the page size, so pages tile from the front. */
	last(total: number): void {
		this.anchor = null;
		this.near = null;
		this.#landed = null;
		this.offset = total <= 0 ? 0 : Math.floor((total - 1) / this.size) * this.size;
	}

	asPager(shown: number, total: number, noun: string): PagerProps {
		return {
			offset: this.place,
			shown,
			total,
			noun,
			onfirst: () => this.goTo(0, total),
			onprevious: () => this.step(-1, total),
			onnext: () => this.step(1, total),
			onlast: () => this.last(total),
			onjump: (position) => this.goTo(position - 1, total)
		};
	}
}

/** The mark `Scroller`'s viewport carries from its first render. */
const SCROLLER_VIEWPORT = 'data-scroll-area-viewport';

/** Walks up to the first scrolling box; a wall does not always own its scroller. */
export function scrollParent(element: HTMLElement): HTMLElement {
	let at = element.parentElement;
	while (at) {
		// By its mark: a scroller's overflow is styled a moment after it mounts.
		if (at.hasAttribute(SCROLLER_VIEWPORT)) return at;
		const overflow = getComputedStyle(at).overflowY;
		if (overflow === 'auto' || overflow === 'scroll') return at;
		at = at.parentElement;
	}
	return document.documentElement;
}

export interface HeldWall<T> {
	items: T[];
	total: number;
	at: number;
	loaded: boolean;
	loading: boolean;
	failed: boolean;
	/** What was caught, for the problem line. */
	failure: unknown;
}

/**
 * A store's page through `CardPaging.fill`, the rows written and the offset landed in one turn.
 * `current` turns false once the store has moved on.
 */
export async function fillHeld<A, T>(
	store: HeldWall<T>,
	paging: CardPaging,
	question: string,
	ask: (query: PageAsk) => Promise<A>,
	read: (answer: A) => Page<T>,
	current: () => boolean
): Promise<void> {
	store.failed = false;
	try {
		/* `loading` only when a request goes out. */
		const asking = (query: PageAsk) => {
			store.loading = true;
			return ask(query);
		};
		const page = await paging.fill(question, () => store.items, asking, read);
		if (page === null || !current()) return;
		store.items = page.rows;
		store.total = page.total;
		store.at = page.offset;
		store.loaded = true;
		paging.land(page.offset);
	} catch (error) {
		if (!current()) return;
		[store.failed, store.failure] = [true, error];
	} finally {
		if (current()) store.loading = false;
	}
}
