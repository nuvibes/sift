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

const AHEAD_SCREENS = 2;

function playerOver(): boolean {
	return page.state.asset !== undefined || mini.showing;
}

interface WallParts {
	grid: Grid;
	order: WallOrder;
	source(): RowSource;
	media(): WallMedia;
	reader: Reader;
	shown: WallWindow;
	remember(): void;
}

export class WallCatchUp {
	private wall: WallParts;
	private owed = false;
	private tried: { view: unknown; offset: number } | null = null;
	private settledWas: number;
	private heldForPlayer = $state(false);
	private askedThisTurn: Promise<unknown> | undefined;
	readonly pace = new WalkingPace((taken) => {
		const asked = this.catchUp(taken);
		this.wall.media().rearm();
		return asked;
	});

	constructor(wall: WallParts) {
		this.wall = wall;
		const { grid, reader, shown } = wall;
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
		this.settledWas = untrack(() => imports.settled);
		$effect(() => {
			const now = imports.settled;
			untrack(() => {
				if (now === this.settledWas) return;
				this.settledWas = now;
				this.pace.bell();
			});
		});
		$effect(() => {
			void imports.pulse;
			if (imports.busy > 0) untrack(() => this.pace.bell());
		});
		$effect(() => {
			void imports.pulse;
			untrack(() => {
				for (const item of capture.imports) {
					if (!imports.landed(item.id)) continue;
					void Promise.resolve(this.catchUp()).finally(() => capture.settled(item.id));
				}
			});
		});
		whenChanged(arrivals, this.pace);
	}

	payWhatIsOwed(): void {
		const { grid, reader } = this.wall;
		if (!this.owed && !(reader.waiting && reader.still)) return;
		if (grid.reading || document.visibilityState !== 'visible') return;
		this.owed = reader.waiting = false;
		void this.catchUp();
		this.wall.media().rearm();
	}

	catchUp(taken = false): Promise<unknown> | undefined {
		if (this.askedThisTurn) return this.askedThisTurn;
		const { grid } = this.wall;
		const visible = document.visibilityState === 'visible';
		if (!visible || (grid.reading && !taken)) {
			this.owed = true;
			return;
		}
		if (grid.reading) {
			const turned = grid.loading;
			const again = grid.askAgain();
			return this.askedNow(turned ? again.then(() => this.wall.remember()) : again);
		}
		return this.askedNow(
			untrack(() => {
				const fetches = this.atTheStart();
				const start = fetches ? { at: 0 } : this.whereItIs();
				return grid.loadAt(this.wall.order.fullQuery, start, { quiet: true, fetches, taken });
			})
		);
	}

	private atTheStart(): boolean {
		const { grid, reader } = this.wall;
		if (reader.tooMany || reader.row() > 0) return false;
		return grid.joins ? grid.offset === 0 : grid.fromStart;
	}

	private whereItIs(): PageStart {
		const { grid, order } = this.wall;
		const first = grid.joins ? undefined : grid.rows[0]?.tiles[0]?.id;
		const anchor =
			order.byMeaning || !this.wall.source().anchored
				? undefined
				: (grid.forgottenFirst ?? first ?? grid.items[0]?.id);
		return anchor === undefined ? { at: grid.offset } : { from: anchor, near: grid.offset };
	}

	private askedNow(asked: Promise<unknown>): Promise<unknown> {
		this.askedThisTurn = asked;
		queueMicrotask(() => (this.askedThisTurn = undefined));
		return asked;
	}

	opinionMoved(): void {
		if (playerOver()) this.heldForPlayer = true;
		else void this.catchUp();
	}

	letThemIn(view: { top: number }): void {
		const { grid, order, reader, shown } = this.wall;
		if (grid.joins || !grid.fromStart || grid.offset === 0) return;
		if (grid.reading || !reader.still || reader.tooMany) return;
		if (view.top > shown.height * AHEAD_SCREENS) return;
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
