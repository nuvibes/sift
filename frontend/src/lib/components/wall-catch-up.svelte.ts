/**
 * Keeping a wall of files current while somebody looks at it: re-reading the page showing, in
 * place, whenever files arrive, leave or gain a picture.
 *
 * New files come in by themselves. At the top of the wall a re-read asks for its start, so the newest
 * are there as it lands. Further down, and on a later page, it is anchored on the page's first file:
 * the page keeps its files, the pager says where they now stand, and those before it come in as the
 * top nears (`letThemIn`). What an answer may put in, and when, is `Reader`'s to say. Constructed
 * while the wall initialises, because it keeps effects of its own.
 */

import { untrack } from 'svelte';
import { page } from '$app/state';
import { capture } from '$lib/capture/capture.svelte';
import type { Grid, PageStart, RowSource } from '$lib/grid/grid.svelte';
import { arrivals, WalkingPace, whenChanged } from '$lib/library/changes.svelte';
import { imports } from '$lib/library/imports.svelte';
import { mini } from '$lib/player/mini.svelte';
import type { WallWindow } from '$lib/grid/wall-window.svelte';
import type { WallMedia } from './wall-media.svelte';
import type { WallOrder } from './wall-order.svelte';
import type { Reader } from './wall-reader.svelte';

/** How many screenfuls from the top of a page the files before it are asked for. */
const AHEAD_SCREENS = 2;

/** Whether this tab's own player is open over the wall: the popout, or the corner panel. */
function playerOver(): boolean {
	return page.state.asset !== undefined || mini.showing;
}

/** What a wall's re-reads read and touch. */
interface WallParts {
	grid: Grid;
	order: WallOrder;
	source(): RowSource;
	media(): WallMedia;
	reader: Reader;
	shown: WallWindow;
	/** Write the page's first file into the address once a page lands. */
	remember(): void;
}

export class WallCatchUp {
	private wall: WallParts;
	/* A re-read that could not be made when asked (a read in flight, or a hidden window), made
	   when it can be: dropped, a hidden window would go on showing deleted files. */
	private owed = false;
	private tried: { view: unknown; offset: number } | null = null;
	private settledWas: number;
	/** An opinion re-read held while this tab's own player was over the wall. */
	private heldForPlayer = $state(false);
	/* The read asked in this flush: one live message rings several bells together, and a read asked
	   after them all covers each. A later ask while it is out is owed, never joined. */
	private askedThisTurn: Promise<unknown> | undefined;
	/** The re-read the feed's bells ask for, at a walking pace; this tab's own write reads now. */
	readonly pace = new WalkingPace((taken) => {
		const asked = this.catchUp(taken);
		this.wall.media().rearm();
		return asked;
	});

	constructor(wall: WallParts) {
		this.wall = wall;
		const { grid, reader, shown } = wall;
		/* The moment a menu closes, a press ends or a preview stops, what waited comes in. */
		$effect(() => {
			void [grid.reading, reader.waiting && reader.still];
			untrack(() => this.payWhatIsOwed());
		});
		$effect(() => {
			const view = shown.view;
			void [grid.reading, grid.offset, reader.still, reader.tooMany];
			untrack(() => this.letThemIn(view));
		});
		$effect(() => {
			if (!this.heldForPlayer || playerOver()) return;
			untrack(() => {
				this.heldForPlayer = false;
				void this.catchUp();
			});
		});
		/* Work finished, so there is something new; not on mount, which would repeat the first read. */
		this.settledWas = untrack(() => imports.settled);
		$effect(() => {
			const now = imports.settled;
			untrack(() => {
				if (now === this.settledWas) return;
				this.settledWas = now;
				this.pace.bell();
			});
		});
		/* While a scan runs, on every push, so a tile appears within the pace of Sift reading it. */
		$effect(() => {
			void imports.pulse;
			if (imports.busy > 0) untrack(() => this.pace.bell());
		});
		/* A placeholder hands over to the real tile the moment the row exists: re-read first and
		   cleared after, so the tile is on screen before the placeholder leaves. */
		$effect(() => {
			void imports.pulse;
			untrack(() => {
				for (const item of capture.imports) {
					if (!imports.landed(item.id)) continue;
					void Promise.resolve(this.catchUp()).finally(() => capture.settled(item.id));
				}
			});
		});
		/* Files entered the library, left it, moved or gained a picture; the queue changes no tile. */
		whenChanged(arrivals, this.pace);
	}

	/** Make a re-read that is owed, if one is and it can be made now. */
	payWhatIsOwed(): void {
		const { grid, reader } = this.wall;
		if (!this.owed && !(reader.waiting && reader.still)) return;
		if (grid.reading || document.visibilityState !== 'visible') return;
		this.owed = reader.waiting = false;
		void this.catchUp();
		this.wall.media().rearm();
	}

	/** Re-read the page showing, where it is, or the wall's start from its top. Returns the ask, for
	 *  the placeholder handover. With something `taken`, a page still on its way is asked for again
	 *  and its first answer dropped. */
	catchUp(taken = false): Promise<unknown> | undefined {
		if (this.askedThisTurn) return this.askedThisTurn;
		const { grid } = this.wall;
		const visible = document.visibilityState === 'visible';
		if (!visible || (grid.reading && !taken)) {
			this.owed = true;
			return;
		}
		if (grid.reading) {
			// A page somebody asked for is remembered as it lands: the read it replaces returns first.
			const turned = grid.loading;
			const again = grid.askAgain();
			return this.askedNow(turned ? again.then(() => this.wall.remember()) : again);
		}
		// Quiet: nobody asked for this one. See `loadAt`.
		return this.askedNow(
			untrack(() => {
				const fetches = this.atTheStart();
				const start = fetches ? { at: 0 } : this.whereItIs();
				return grid.loadAt(this.wall.order.fullQuery, start, { quiet: true, fetches, taken });
			})
		);
	}

	/** Whether what is on screen is the wall's own start. */
	private atTheStart(): boolean {
		const { grid, reader } = this.wall;
		if (reader.tooMany || reader.row() > 0) return false;
		return grid.joins ? grid.offset === 0 : grid.fromStart;
	}

	private whereItIs(): PageStart {
		const { grid, order } = this.wall;
		/* Not anchored when asking by meaning (an anchor deep in the ranking is not in the set), nor
		   where the source cannot be anchored. The first file DRAWN: a page filled backwards holds
		   some it does not draw. */
		const first = grid.joins ? undefined : grid.rows[0]?.tiles[0]?.id;
		const anchor =
			order.byMeaning || !this.wall.source().anchored
				? undefined
				: (grid.forgottenFirst ?? first ?? grid.items[0]?.id);
		// With where the page is, so a first file deleted since is not a jump to the top: `near`.
		return anchor === undefined ? { at: grid.offset } : { from: anchor, near: grid.offset };
	}

	private askedNow(asked: Promise<unknown>): Promise<unknown> {
		this.askedThisTurn = asked;
		queueMicrotask(() => (this.askedThisTurn = undefined));
		return asked;
	}

	/* A heart, stars or a view moved a file in an order that hangs on them. Held while this tab's
	   own player is over the wall, which reorders nothing under it, and made once it has gone. */
	opinionMoved(): void {
		if (playerOver()) this.heldForPlayer = true;
		else void this.catchUp();
	}

	/** The files before a page read from the wall's start come in as somebody nears its top: a page
	 *  of them at a time over the rows on screen, and at the top the newest there are. */
	letThemIn(view: { top: number }): void {
		const { grid, order, reader, shown } = this.wall;
		if (grid.joins || !grid.fromStart || grid.offset === 0) return;
		if (grid.reading || !reader.still || reader.tooMany) return;
		if (view.top > shown.height * AHEAD_SCREENS) return;
		// Asked once from one place, so an answer that failed is not asked for in a loop.
		if (this.tried?.view === view && this.tried.offset === grid.offset) return;
		this.tried = { view, offset: grid.offset };
		if (reader.row() === 0) {
			void this.catchUp();
			return;
		}
		const at = Math.max(0, grid.offset - grid.pageSize);
		void grid.loadAt(order.fullQuery, { at }, { quiet: true, fetches: true });
	}
}
