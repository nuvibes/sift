import { untrack } from 'svelte';

import type { PagerProps } from '$lib/components/common/Pager.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import type { Anchor, PageAsk } from './anchor';
import { cardsIn, joinCards } from './joined-cards.svelte';
import { PAGE_SCREENS } from './justify';
import type { Reading } from './reads';

const SERVER_PAGE_CAP = 200;

interface Measurement {
	areaWidth: number;
	areaHeight: number;
	cardWidth: number;
	cardHeight: number;
	gap: number;
}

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

interface Pending {
	question: string;
	from: number;
	upTo: number;
	answer: Promise<unknown>;
}

export class CardPaging {
	#fallback: number;

	#areaWidth = $state(0);
	#areaHeight = $state(0);

	#cardWidth = $state(0);
	#cardHeight = $state(0);
	#gap = $state(0);

	#everRead = false;

	offset = $state(0);

	anchor = $state<string | null>(null);

	near: number | null = null;

	#wall: string | null;

	#served: Served | null = null;

	#joinable: boolean;

	#held = $state(0);

	#over = false;

	#wentBack = false;

	#busy = false;

	arriving = true;

	landings = $state(0);

	range = $state({ offset: 0, shown: 0 });

	failed = $state<'before' | 'after' | null>(null);

	rested: (position: number) => void = () => {};

	get joins(): boolean {
		return this.#joinable && phoneWidth.yes;
	}

	showing = $state<string | null>(null);

	#serve(served: Served, joined = false): void {
		this.#served = served;
		if (this.joins) this.#held = served.size;
		if (!joined) this.showing = `${served.question}\n${served.offset}`;
	}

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

	said(shown: number): { joined: boolean; offset: number; shown: number } {
		return this.joins && this.range.shown > 0
			? { joined: true, ...this.range }
			: { joined: this.joins, offset: this.place, shown };
	}

	#start(): void {
		[this.#over, this.arriving, this.failed] = [false, true, null];
		if (this.#held !== 0) this.#held = 0;
	}

	#drawn = $state<{ question: string; offset: number } | null>(null);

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

	async fill<A, T>(
		question: string,
		held: () => readonly T[],
		ask: (query: PageAsk) => Promise<A>,
		read: (answer: A) => Page<T>
	): Promise<Filled<A, T> | null> {
		const ticket = ++this.#ticket;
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

	#keep<T>(how: string, have: T[]): Filled<never, T> | null {
		const served = this.#served;
		if ((how !== 'over' && how !== 'under') || !served) return null;
		this.failed = how === 'over' ? 'before' : 'after';
		[this.#held, this.offset, this.#wentBack] = [served.size, served.offset, true];
		return { rows: have, total: served.total, offset: served.offset, answer: null };
	}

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
		if (more.offset === from) {
			const rows = [...have, ...more.rows].slice(0, size);
			this.#serve({ question, offset, size, count: rows.length, total: more.total });
			return { rows, total: more.total, offset, answer };
		}
		return undefined;
	}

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

	get query(): PageAsk {
		const limit = Math.min(this.size, SERVER_PAGE_CAP);
		if (this.anchor === null) return { limit, offset: this.offset };
		return this.near === null
			? { limit, from: this.anchor }
			: { limit, from: this.anchor, near: this.near };
	}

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
		queueMicrotask(() => {
			if (this.#landed === at && this.offset === at) this.#landed = null;
		});
	}

	get place(): number {
		return this.anchor !== null && this.near !== null ? this.near : this.offset;
	}

	arrive(anchor: Anchor | null): void {
		this.anchor = anchor?.from ?? null;
		this.near = anchor?.near ?? null;
		this.#landed = null;
		this.offset = 0;
	}

	forget(): void {
		this.anchor = null;
		this.near = null;
	}

	restart(): boolean {
		this.anchor = null;
		this.near = null;
		this.#landed = null;
		if (this.offset === 0) return false;
		this.offset = 0;
		return true;
	}

	#perRow = $derived(
		this.#cardWidth <= 0
			? 1
			: Math.max(1, Math.floor((this.#areaWidth + this.#gap) / (this.#cardWidth + this.#gap)))
	);

	#page = $derived.by(() => {
		if (this.#areaWidth <= 0 || this.#areaHeight <= 0) return this.#fallback;
		if (this.#cardWidth <= 0 || this.#cardHeight <= 0) return this.#fallback;

		const rows = Math.max(
			1,
			Math.floor((this.#areaHeight + this.#gap) / (this.#cardHeight + this.#gap))
		);

		return Math.min(SERVER_PAGE_CAP, this.#perRow * rows * PAGE_SCREENS);
	});

	readonly size = $derived(this.joins ? Math.max(this.#page, this.#held) : this.#page);

	cards = (element: HTMLElement): (() => void) => {
		const area = scrollParent(element);

		const read = () => {
			const style = getComputedStyle(element);
			// quirk: A browser gives rowGap as the word normal on a box that is not a grid
			const rowGap = parseFloat(style.rowGap);
			this.#gap = Number.isFinite(rowGap) ? rowGap : 0;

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
		this.offset = to - (to % this.#perRow);
		if (was[0] === this.offset && was[1] === this.size) this.landings += 1;
	}

	step(direction: 1 | -1, total: number): void {
		this.goTo(this.place + direction * this.size, total);
	}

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

const SCROLLER_VIEWPORT = 'data-scroll-area-viewport';

export function scrollParent(element: HTMLElement): HTMLElement {
	let at = element.parentElement;
	while (at) {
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
	failure: unknown;
}

export async function fillHeld<A, T>(
	store: HeldWall<T>,
	paging: CardPaging,
	question: string,
	ask: (query: PageAsk) => Promise<A>,
	read: (answer: A) => Page<T>,
	reading: Reading
): Promise<void> {
	store.failed = false;
	try {
		const asking = (query: PageAsk) => {
			store.loading = true;
			return ask(query);
		};
		await reading.settle(
			() => paging.fill(question, () => store.items, asking, read),
			(page) => {
				if (page === null) return;
				store.items = page.rows;
				store.total = page.total;
				store.at = page.offset;
				store.loaded = true;
				paging.land(page.offset);
			}
		);
	} catch (error) {
		if (!reading.latest()) return;
		[store.failed, store.failure] = [true, error];
	} finally {
		if (reading.latest()) store.loading = false;
	}
}
