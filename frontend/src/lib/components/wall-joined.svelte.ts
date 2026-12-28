/**
 * A phone's wall of files as one scroll: the next page is joined under the last before the end is
 * reached, the one before is joined above on the way back up, and pages far away are let go. The
 * files on screen never move for any of it: the scroll is put right by as much as they did.
 */

import { untrack } from 'svelte';
import {
	continuable,
	readList,
	SERVER_PAGE_CAP,
	stillListed,
	type Grid,
	type GridItem,
	type PageStart,
	type RowSource,
	type WallQuery
} from '$lib/grid/grid.svelte';
import type { WallWindow } from '$lib/grid/wall-window.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { keptBy, type KeptPlace } from '$lib/components/shell/page-scroll';

/** How many screenfuls from an end of what is held the next page is asked for. */
const AHEAD_SCREENS = 2;

/** Past this many files, the pages furthest from the screen are let go. */
export const MOST_HELD = 400;

/** How long a scroll rests before the address says where it is. */
const RESTED_MS = 200;

type Way = 'after' | 'before';

interface JoinedParts {
	grid: Grid;
	shown: WallWindow;
	source(): RowSource;
	query(): WallQuery;
	/** Whether something is picked: no file held is let go, or its pick would go with it. */
	picking(): boolean;
	/** Write the file the top row starts with, and its position, into the address. */
	remember(id: string | undefined, position: number): void;
	/** Read the wall from somewhere else. */
	turn(start: PageStart): void;
}

export class JoinedWall {
	private wall: JoinedParts;
	/** What is on screen, for the line that says it: its first position, and how many. */
	range = $state({ offset: 0, shown: 0 });
	/** The page that could not be read; asked again on the next scroll, or by its press. */
	failed = $state<Way | null>(null);
	private busy = $state(false);
	private failedAt: unknown;
	/* The tiles on screen at the last look, by which the scroll is put right. */
	private seen: { id: string; y: number }[] = [];
	/* On the list's first row, where a newer file comes in over it rather than out of sight. */
	private onFirstRow = true;
	/* A page asked for is on its way, and is shown from its first row when it lands. */
	private arriving = false;
	private landed: string | undefined;
	/* What the address says: the file the top row starts with, and its position. */
	private kept: { id: string | undefined; position: number } = { id: undefined, position: 0 };
	private resting: ReturnType<typeof setTimeout> | undefined;
	/** How far past the first row of the page on its way to stop, on a step back. */
	private past = 0;
	private nextPast = 0;

	constructor(wall: JoinedParts) {
		this.wall = wall;
		const { grid, shown } = wall;
		grid.joins = untrack(() => phoneWidth.yes);
		$effect(() => {
			const joins = phoneWidth.yes;
			untrack(() => this.reshape(joins));
		});
		$effect(() => {
			void grid.wall;
			void grid.loading;
			void shown.box;
			if (grid.joins) untrack(() => this.settle());
		});
		$effect(() => {
			const view = shown.view;
			void [grid.items, grid.reading, this.busy];
			if (grid.joins) untrack(() => this.reach(view));
		});
		$effect(() => () => clearTimeout(this.resting));
	}

	/** The page asked for next is shown from its first row. */
	begin(): void {
		this.arriving = true;
		this.past = this.nextPast;
		this.nextPast = 0;
	}

	/** What the pager says: what is on screen, or the page that is. */
	get said(): { joined: boolean; offset: number; shown: number; total: number } {
		const { joins, said } = this.wall.grid;
		return { ...said, ...(joins && this.range.shown > 0 ? this.range : {}), joined: joins };
	}

	/** A phone turned on its side may be a wide window: the wall changes shape where it stands. */
	private reshape(joins: boolean): void {
		const { grid } = this.wall;
		if (grid.joins === joins) return;
		const { id, position } = grid.joins
			? this.kept
			: { id: grid.items[0]?.id, position: grid.offset };
		[grid.joins, grid.seam, grid.above] = [joins, 0, 0];
		const named = position > 0 && id !== undefined && this.wall.source().anchored;
		this.wall.turn(named ? { from: id, near: position } : { at: position });
	}

	/** Follow the scrolling box, the tiles mounted with it, and keep its place for a step back. */
	follow(scroller: HTMLElement): () => void {
		const forgetTiles = this.wall.shown.listen(scroller);
		const moved = () => {
			if (!this.wall.grid.joins) return;
			this.look();
			clearTimeout(this.resting);
			this.resting = setTimeout(() => this.remember(), RESTED_MS);
		};
		scroller.addEventListener('scroll', moved, { passive: true });
		const forget = keptBy(scroller, {
			capture: () => (this.wall.grid.joins ? this.capture() : null),
			place: (kept) => this.place(kept)
		});
		return () => {
			scroller.removeEventListener('scroll', moved);
			forget();
			forgetTiles();
		};
	}

	/** Say in the address where the wall stands, unless a page is on its way. */
	remember(): void {
		if (this.arriving) return;
		const { grid } = this.wall;
		const top = this.onFirstRow ? 0 : this.range.offset;
		const id = grid.items[top - grid.offset]?.id;
		this.kept = { id, position: top };
		this.wall.remember(id, top);
	}

	/** Go to the nth file, counting from one as the pager and the scrubber do. */
	jumpTo = (position: number): void => this.wall.turn({ at: Math.max(0, position - 1) });

	/** Ask again for the page that could not be read. */
	again(): void {
		this.failed = null;
		this.reach(this.wall.shown.view);
	}

	private yOf(id: string | undefined): number | undefined {
		return this.wall.grid.wall.tiles.find((tile) => tile.id === id)?.y;
	}

	private capture(): KeptPlace {
		const { id, position } = this.kept;
		const from = this.yOf(id) ?? this.wall.grid.wall.tiles[0]?.y ?? 0;
		return { at: position, past: Math.round(this.wall.shown.top - from) };
	}

	/** Put back a place kept for this wall; no while the page it stands on is on its way. */
	private place(kept: KeptPlace): boolean {
		const { grid, shown } = this.wall;
		if (!grid.joins) return true;
		if (this.arriving || grid.loading) return false;
		const from = this.yOf(this.landed);
		if (from === undefined) return true;
		if (kept.at > 0 && !this.wall.source().anchored && grid.offset === 0) {
			this.nextPast = kept.past;
			this.wall.turn({ at: kept.at });
			return true;
		}
		shown.scrollTo(from + kept.past);
		this.look();
		return true;
	}

	/* The wall was laid out again: a page asked for is shown from its start, and under anything
	   else the files on screen stay where they are. */
	private settle(): void {
		const { grid, shown } = this.wall;
		if (this.arriving) {
			if (grid.loading) return;
			this.arriving = false;
			this.failed = null;
			const first = grid.wall.tiles[0];
			this.landed = first?.id;
			if (grid.offset === 0 && this.past === 0) shown.toStart();
			else shown.scrollTo((first?.y ?? 0) + this.past);
			this.look();
			this.remember();
			return;
		}
		if (!this.onFirstRow) {
			const now = new Map(grid.wall.tiles.map((tile) => [tile.id, tile.y]));
			const held = this.seen.find((tile) => now.has(tile.id));
			const by = held ? (now.get(held.id) ?? held.y) - held.y : 0;
			if (by !== 0) shown.scrollTo(shown.top + by);
		}
		this.look();
	}

	/** Read what is on screen now. */
	private look(): void {
		const { grid, shown } = this.wall;
		shown.look();
		const { tiles } = grid.wall;
		const top = shown.top;
		const bottom = top + shown.height;
		if (tiles.length === 0) return;
		/* With no file on screen, a tall header over the wall or a note under it, the nearest row. */
		const below = tiles.findIndex((tile) => tile.y + tile.height > top);
		const from = below === -1 ? tiles.findIndex((tile) => tile.y === tiles.at(-1)?.y) : below;
		const end = Math.max(bottom, (tiles[from]?.y ?? 0) + 1);
		const past = tiles.findIndex((tile, index) => index > from && tile.y >= end);
		this.seen = tiles.slice(from, past === -1 ? undefined : past).map(({ id, y }) => ({ id, y }));
		const offset = grid.offset + grid.filled.skipped + from;
		this.onFirstRow = offset === 0;
		if (offset !== this.range.offset || this.seen.length !== this.range.shown)
			this.range = { offset, shown: this.seen.length };
	}

	/** Join the next page wherever the screen has come near an end of what is held. */
	private reach(view: { top: number; height: number }): void {
		const { grid } = this.wall;
		if (this.busy || this.arriving || grid.reading || grid.failed !== null) return;
		if (grid.items.length === 0 || view.height <= 0) return;
		if (this.failed !== null && this.failedAt === view) return;
		const room = view.height * AHEAD_SCREENS;
		/* Files newer than the page asked for wait to be let in (`letThemIn`); those older are joined. */
		if (grid.askedAt > 0 && grid.offset > 0 && view.top - grid.above < room)
			void this.join('before', view);
		else if (!grid.atTheEnd && grid.wall.height - (view.top + view.height) < room)
			void this.join('after', view);
	}

	private async join(way: Way, view: unknown): Promise<void> {
		const { grid } = this.wall;
		const { showing, offset } = grid;
		const edge = way === 'after' ? grid.items.at(-1)?.id : grid.items[0]?.id;
		this.busy = true;
		try {
			const size = way === 'after' ? grid.pageSize : Math.min(grid.pageSize, offset);
			const answer = await readList(this.wall.source(), this.wall.query(), this.asks(way, size));
			const still = way === 'after' ? grid.items.at(-1)?.id : grid.items[0]?.id;
			/* The wall was read again meanwhile: what is held is no longer what this continues. */
			if (grid.showing !== showing || grid.reading || still !== edge || grid.offset !== offset)
				return;
			this.failed = null;
			const fresh = stillListed(answer.items).filter((item) => !grid.byId.has(item.id));
			if (way === 'after') this.under(fresh, answer.total, answer.items.length < size);
			else if (fresh.length > 0 || offset === size) this.over(fresh, offset - size);
			else this.stop(way, view);
		} catch {
			this.stop(way, view);
		} finally {
			this.busy = false;
		}
	}

	/** Nothing to join that way: not asked again until the wall is scrolled. */
	private stop(way: Way, view: unknown): void {
		this.failed = way;
		this.failedAt = view;
	}

	private asks(way: Way, size: number): Record<string, string | number> {
		const { grid } = this.wall;
		const limit = Math.min(size, SERVER_PAGE_CAP);
		if (way === 'before') return { offset: grid.offset - limit, limit };
		const last = grid.items.at(-1)?.id;
		if (last !== undefined && continuable(this.wall.query())) return { after: last, limit };
		return { offset: grid.offset + grid.items.length, limit };
	}

	/** A page joined under the last row, and the rows far above let go. */
	private under(fresh: GridItem[], total: number, short: boolean): void {
		const { grid, shown } = this.wall;
		grid.total = total;
		grid.items = [...grid.items, ...fresh];
		grid.loaded = grid.items.length;
		grid.ended = short || fresh.length === 0;
		const far = shown.top - shown.height * AHEAD_SCREENS;
		let going = grid.filled.skipped;
		let height = 0;
		let y = grid.above;
		for (const row of grid.rows) {
			const tall = row.height + grid.caption + grid.gutter;
			if (!this.tooMany(grid.items.length - going) || y + tall > far) break;
			y += tall;
			height += tall;
			going += row.tiles.length;
		}
		if (height === 0) return;
		grid.items = grid.items.slice(going);
		grid.seam = Math.max(0, grid.seam - going);
		grid.offset += going;
		grid.askedAt += going;
		grid.above += height;
	}

	/** A page joined over the first row, in the room kept for it, and the rows far below let go. */
	private over(fresh: GridItem[], from: number): void {
		const { grid, shown } = this.wall;
		const tall = grid.wall.height - grid.above;
		const was = grid.offset;
		grid.items = [...fresh, ...grid.items];
		grid.loaded = grid.items.length;
		grid.seam += fresh.length;
		grid.offset = from <= 0 ? 0 : was - fresh.length;
		grid.askedAt = Math.max(0, grid.askedAt - (was - grid.offset));
		const left = grid.above - (grid.wall.height - grid.above - tall);
		if (grid.offset === 0) grid.above = 0;
		else grid.above = left < shown.height * AHEAD_SCREENS ? grid.roomAbove() : left;
		this.letGoBelow(shown.top + shown.height * (1 + AHEAD_SCREENS) + grid.above - left);
	}

	private letGoBelow(far: number): void {
		const { grid } = this.wall;
		let kept = grid.filled.skipped;
		let y = grid.above;
		for (const row of grid.rows) {
			if (y > far && this.tooMany(kept)) break;
			y += row.height + grid.caption + grid.gutter;
			kept += row.tiles.length;
		}
		if (!this.tooMany(grid.items.length) || kept >= grid.items.length) return;
		grid.items = grid.items.slice(0, kept);
		grid.seam = Math.min(grid.seam, kept);
		grid.ended = false;
	}

	private tooMany(files: number): boolean {
		return files > MOST_HELD && !this.wall.picking();
	}
}
