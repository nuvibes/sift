// SPDX-License-Identifier: AGPL-3.0-or-later
/* What is picked on a wall of files: tiles by their ids, up to `MOST_SELECTED` rows of the whole
 * question read by id, or everything the question matches, which the server keeps (`Everything`). */

import { ApiError } from '$lib/api/client';
import { Selection } from '$lib/components/common/selection.svelte';
import { filesSaid } from '$lib/entity/entity-counts';
import { Everything, KeptSelection, MOST_UNTICKED } from '$lib/library/kept-selection.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import {
	MOST_SELECTED,
	readBlock,
	SERVER_PAGE_CAP,
	type Grid,
	type GridItem,
	type RowSource,
	type WallQuery
} from './grid.svelte';

/** What puts a wall's files in order, and never says which files they are. */
const ORDER_ONLY: ReadonlySet<string> = new Set(['sort', 'seed', 'shuffle_width', 'pinned_first']);

/** Which files a question matches, as a string that moves only when they may. */
export function filesAskedFor(query: WallQuery): string {
	return JSON.stringify(
		Object.entries(query)
			// Left out and off are the same search.
			.filter(([name, value]) => !ORDER_ONLY.has(name) && !(name === 'meaning' && value === '0'))
			.sort(([one], [other]) => one.localeCompare(other))
	);
}

/** A wall's question as one of the library's files: with what makes the list the wall is of. A
 * filter of the same name stays, and both hold. */
function asOfFiles(query: WallQuery, source: RowSource): WallQuery {
	const asked: Record<string, string | readonly string[]> = { ...query };
	for (const [name, value] of Object.entries(source.kept ?? {}))
		asked[name] = [...[query[name] ?? []].flat(), value];
	return asked;
}

interface WallFacts {
	grid: Grid;
	query: () => WallQuery;
	/** The file a row is about: itself, or on a wall of moments the video it was cut from. */
	fileOf: (row: GridItem) => string;
	/** Which wall this is: the server keeps one selection a wall. */
	wall: string;
}

const NONE: ReadonlySet<string> = new Set();

export class WallPicks extends Selection {
	#wall: WallFacts;
	/* The rows a pick of the question reached past the page, for their files and their media. */
	#beyond = new Map<string, GridItem>();

	#kept = $state.raw<KeptSelection | null>(null);
	#question = '';
	#unticked = $state.raw<ReadonlySet<string>>(NONE);
	/* A press that would have unticked more than the server can leave out. */
	#refused = $state(false);
	#bytes: number | undefined;

	#from: string | null = null;
	#base: ReadonlySet<string> = NONE;
	#sweep: 'pick' | 'unpick' | null = null;
	#back: ReadonlySet<string>[] = [];
	#forward: ReadonlySet<string>[] = [];

	/** Everything the question matches, less what was unticked; null for a pick held by id. */
	readonly everything = $derived(
		this.#kept === null ? null : new Everything(this.#kept, this.#unticked)
	);

	constructor(wall: WallFacts) {
		super();
		this.#wall = wall;
	}

	/** What the bar is told of the whole question: what it offers, and what it says meanwhile. */
	get bar() {
		const whole = this.everything;
		if (whole === null)
			return {
				onselectall: () => this.pickRows(),
				onselecteverything: this.#wall.grid.source.kept ? () => this.pickEverything() : undefined
			};
		return {
			listing: whole.kept.state === 'listing',
			onstartagain:
				this.#refused || this.#unticked.size >= MOST_UNTICKED
					? () => this.pickEverything()
					: undefined,
			// The wall's own size, which says nothing of the files unticked.
			size: this.#unticked.size === 0 ? this.#bytes : undefined
		};
	}

	/** Everything, where this tile is part of it, for a menu opened on one. */
	wholeAt(id: string): Everything | null {
		return this.has(id) ? this.everything : null;
	}

	/** A row past the page that a pick of the question reached. */
	beyond(row: string): GridItem | undefined {
		return this.#beyond.get(row);
	}

	get rowsBeyond(): readonly GridItem[] {
		return [...this.#beyond.values()];
	}

	/** The files a set of rows is about, in order and once each: two marks of one video are one. */
	files(rows: readonly string[]): string[] {
		const { grid, fileOf } = this.#wall;
		const files = new Set<string>();
		for (const row of rows) {
			const known = grid.byId.get(row) ?? (this.beyondScreen ? this.#beyond.get(row) : undefined);
			files.add(known ? fileOf(known) : row);
		}
		return [...files];
	}

	/** Pick the question's first `MOST_SELECTED` rows by id, without moving the wall. A failure
	 * picks nothing: some of them picked and called all would be acted on. */
	async pickRows(): Promise<void> {
		try {
			this.#hold(await this.#wall.grid.everyRow(this.#wall.query()));
		} catch (failure) {
			toasts.show("Sift couldn't read every file that matches, so no files were selected", {
				tone: 'error',
				failure
			});
		}
	}

	#hold(rows: readonly GridItem[]): void {
		this.#beyond = new Map(rows.map((row) => [row.id, row]));
		this.#drop();
		super.pickWholeQuery(rows.map((row) => row.id));
	}

	/** Pick every file the question matches, on whichever page. */
	async pickEverything(): Promise<void> {
		const { grid, query, wall } = this.#wall;
		const asked = query();
		const question = filesAskedFor(asked);
		const { total, totalBytes } = grid;
		let kept: KeptSelection;
		try {
			kept = await KeptSelection.make(asOfFiles(asked, grid.source), wall);
		} catch (failure) {
			toasts.show(said(failure) ?? "Sift couldn't select the files. Try again.", {
				tone: 'error',
				failure
			});
			return;
		}
		// Another question is on the wall by now, or the wall is gone.
		if (this.#left || question !== filesAskedFor(query())) {
			kept.letGo();
			return;
		}
		this.#drop();
		super.hold([]);
		super.forgetSteps();
		this.#kept = kept;
		this.#question = question;
		this.#bytes = kept.files === total && totalBytes !== null ? totalBytes : undefined;
		if (kept.state === 'listing') void this.#whenListed(kept);
	}

	async #whenListed(kept: KeptSelection): Promise<void> {
		const ready = await kept.listed();
		if (this.#kept !== kept) return;
		if (ready && kept.files > this.#unticked.size) return;
		this.#drop();
		if (!ready)
			toasts.show("Sift couldn't list the files in that selection. Select them again.", {
				tone: 'error'
			});
	}

	/** The files by id, for an action that takes no more than `MOST_SELECTED` and is under it: the
	 * pick is held by id from here. Null, and said, where the wall no longer shows those files. */
	async byId(): Promise<string[] | null> {
		const whole = this.everything;
		if (whole === null) return this.files([...this.ids]);
		const { grid, query } = this.#wall;
		const rows = new Map<string, GridItem>();
		try {
			for (let at = 0; ; at += SERVER_PAGE_CAP) {
				const block = await readBlock(grid.source, query(), at, SERVER_PAGE_CAP);
				for (const row of block) if (this.has(row.id)) rows.set(row.id, row);
				if (block.length < SERVER_PAGE_CAP || rows.size > whole.count) break;
			}
		} catch (failure) {
			toasts.show("Sift couldn't read the files you selected. Try again.", {
				tone: 'error',
				failure
			});
			return null;
		}
		if (this.everything !== whole) return null;
		if (rows.size !== whole.count) {
			this.clear();
			toasts.show('The files here changed after you selected them. Select them again.', {
				tone: 'error'
			});
			return null;
		}
		this.#hold([...rows.values()]);
		return [...rows.keys()];
	}

	/** The wall asks something now: a selection of everything was of the question it was made of. */
	asks(query: WallQuery): void {
		if (this.#kept !== null && filesAskedFor(query) !== this.#question) this.#drop();
	}

	/** An action was refused: whether the selection is still there is the server's to say. */
	async refused(): Promise<void> {
		const kept = this.#kept;
		if (kept !== null && !(await kept.stillKept()) && this.#kept === kept) this.#drop();
	}

	#left = false;

	/** The wall is gone from the screen. */
	leave(): void {
		this.#left = true;
		this.#drop();
	}

	#drop(): void {
		const kept = this.#kept;
		if (kept === null) return;
		this.#kept = null;
		this.#unticked = NONE;
		this.#refused = false;
		this.#from = null;
		this.#base = NONE;
		this.#back = [];
		this.#forward = [];
		kept.letGo();
	}

	get count(): number {
		return this.everything?.count ?? super.count;
	}

	get isEmpty(): boolean {
		return this.count === 0;
	}

	has(id: string): boolean {
		if (this.#kept === null) return super.has(id);
		return this.#kept.mayHold(id) && !this.#unticked.has(id);
	}

	ordered(items: readonly string[]): string[] {
		return this.#kept === null ? super.ordered(items) : [];
	}

	clear(): void {
		if (this.#kept === null) super.clear();
		else this.#drop();
	}

	only(id: string): void {
		this.#drop();
		super.only(id);
	}

	hold(ids: readonly string[]): void {
		this.#drop();
		super.hold(ids);
	}

	beginRun(id: string): void {
		if (this.#kept === null) return super.beginRun(id);
		this.#sweep = this.has(id) ? 'unpick' : 'pick';
		this.#from = id;
		this.#base = this.#unticked;
	}

	endRun(): void {
		this.#sweep = null;
		super.endRun();
	}

	toggle(id: string): void {
		if (this.#kept === null) return super.toggle(id);
		if (!this.#kept.mayHold(id)) {
			toasts.show(
				"This file was imported after you selected everything, so it isn't in the selection"
			);
			return;
		}
		const next = new Set(this.#unticked);
		if (!next.delete(id)) next.add(id);
		if (!this.#leaveOut(next)) return;
		this.#from = id;
		this.#base = next;
	}

	extendTo(id: string, items: readonly string[]): void {
		const kept = this.#kept;
		if (kept === null) return super.extendTo(id, items);
		const from = this.#from === null ? -1 : items.indexOf(this.#from);
		const to = items.indexOf(id);
		if (to === -1) return;
		if (from === -1) return this.toggle(id);
		const unpick = (this.#sweep ?? (this.has(items[from]) ? 'pick' : 'unpick')) === 'unpick';
		const next = new Set(this.#base);
		for (const between of items.slice(Math.min(from, to), Math.max(from, to) + 1)) {
			if (!unpick) next.delete(between);
			else if (kept.mayHold(between)) next.add(between);
		}
		this.#leaveOut(next);
	}

	/** Everything on the page ticked again, or the whole selection let go where it all is. */
	toggleAll(items: readonly string[]): void {
		if (this.#kept === null) return super.toggleAll(items);
		const next = new Set(this.#unticked);
		for (const id of items) next.delete(id);
		if (next.size === this.#unticked.size) this.#drop();
		else this.#leaveOut(next);
	}

	/* The files unticked are these now: false, and said on the bar, past the most there can be. */
	#leaveOut(next: ReadonlySet<string>): boolean {
		this.#refused = next.size > MOST_UNTICKED;
		if (this.#refused) return false;
		if (this.#kept !== null && next.size >= this.#kept.files) {
			this.#drop();
			return false;
		}
		this.#back.push(this.#unticked);
		this.#forward = [];
		this.#unticked = next;
		return true;
	}

	undo(): boolean {
		return this.#kept === null ? super.undo() : this.#step(this.#back, this.#forward);
	}

	redo(): boolean {
		return this.#kept === null ? super.redo() : this.#step(this.#forward, this.#back);
	}

	#step(from: ReadonlySet<string>[], to: ReadonlySet<string>[]): boolean {
		const next = from.pop();
		if (next === undefined) return false;
		to.push(this.#unticked);
		this.#unticked = next;
		this.#refused = false;
		return true;
	}

	/** The pick by id, for a swap, which takes no selection of everything; let go, and said, where
	 * it is more than a swap offers. */
	async forASwap(): Promise<void> {
		if (this.count <= MOST_SELECTED) {
			await this.byId();
			return;
		}
		this.clear();
		toasts.show(`Select ${filesSaid(MOST_SELECTED)} or fewer to offer them in a swap`, {
			tone: 'error'
		});
	}
}

/** The server's own sentence for a refusal, where it sent one. */
export function said(failure: unknown): string | undefined {
	return failure instanceof ApiError && failure.said ? failure.message : undefined;
}
