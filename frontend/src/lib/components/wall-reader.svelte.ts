/**
 * Somebody looking at a wall of files: how far down it they are, and whether tiles may be put in
 * without moving one they are pressing, menuing or watching.
 */

import { page } from '$app/state';
import { gridAutoplay } from '$lib/grid/autoplay.svelte';
import type { WallReader } from '$lib/grid/coming-in';
import type { Grid } from '$lib/grid/grid.svelte';
import type { WallWindow } from '$lib/grid/wall-window.svelte';
import { dialogs } from '$lib/tips/dialogs.svelte';
import type { WallMedia } from './wall-media.svelte';

/** The longest a preview under a pointer nobody moves holds new files back. */
export const PREVIEW_HOLDS_MS = 10_000;

interface ReaderParts {
	grid: Grid;
	shown: WallWindow;
	media(): WallMedia;
	/** Whether something is picked, for the selection or for a swap. */
	picking(): boolean;
}

export class Reader implements WallReader {
	private wall: ReaderParts;
	private pressing = $state(false);
	private dragging = $state(false);
	private menu = $state(false);
	/** The tile whose preview has held new files back as long as one may. */
	private outstayed = $state<string | null>(null);
	/** New files are waiting to come in. */
	waiting = $state(false);
	/** An answer fell short of what is picked: the files before the page wait for the pick to end. */
	tooMany = $state(false);
	/** How many files came in last, for a screen reader. */
	said = $state(0);
	/** Which batch that was, so the same number twice is said twice. */
	batch = $state(0);

	constructor(wall: ReaderParts) {
		this.wall = wall;
		wall.grid.reader = this;
		$effect(() => (wall.shown.box ? this.follow(wall.shown.box) : undefined));
		$effect(() => {
			if (!wall.picking()) this.tooMany = false;
		});
		$effect(() => {
			const watched = this.watched;
			if (watched === null) this.outstayed = null;
			if (watched === null || !this.waiting) return;
			const leave = setTimeout(() => (this.outstayed = watched), PREVIEW_HOLDS_MS);
			return () => clearTimeout(leave);
		});
	}

	/** The tile whose preview plays under the pointer, where previews play for the pointer alone. */
	private get watched(): string | null {
		const { hovered, previews } = this.wall.media();
		if (hovered === null || gridAutoplay.mode !== 'hover') return null;
		const plays = this.wall.media().playing(hovered) && previews.urlFor(hovered) !== undefined;
		return plays ? hovered : null;
	}

	get still(): boolean {
		if (this.pressing || this.dragging || this.menu) return false;
		if (dialogs.open || page.state.asset !== undefined) return false;
		return this.watched === null || this.watched === this.outstayed;
	}

	picking(): boolean {
		return this.wall.picking();
	}

	row(): number {
		const { grid, shown } = this.wall;
		const top = shown.top - grid.above;
		let y = 0;
		for (const [index, row] of grid.rows.entries()) {
			if (y + (index === 0 ? row.height / 2 : row.height) > top) return index;
			y += row.height + grid.caption + grid.gutter;
		}
		return Math.max(0, grid.rows.length - 1);
	}

	/** A menu opened or closed on the wall. */
	menuOpen = (open: boolean): void => {
		this.menu = open;
	};

	left(short: boolean): void {
		if (short && this.picking()) this.tooMany = true;
		this.waiting = true;
	}

	cameIn(files: number, by: number): void {
		this.waiting = false;
		this.wall.shown.follow(by);
		if (files === 0) return;
		this.said = files;
		this.batch += 1;
	}

	/* A drag takes the press with it: the browser ends the press as one begins. */
	private follow(box: HTMLElement): () => void {
		const press = () => ([this.pressing, this.dragging] = [true, false]);
		const drag = () => (this.dragging = true);
		const letGo = () => (this.pressing = false);
		const dropped = () => ([this.pressing, this.dragging] = [false, false]);
		/* A press let go where no event is told, outside the window. */
		const moved = (event: PointerEvent) => {
			if (this.pressing && event.buttons === 0) letGo();
		};
		box.addEventListener('pointerdown', press, true);
		box.addEventListener('dragstart', drag);
		window.addEventListener('pointerup', letGo, true);
		window.addEventListener('pointercancel', letGo, true);
		window.addEventListener('pointermove', moved, true);
		window.addEventListener('dragend', dropped, true);
		return () => {
			dropped();
			box.removeEventListener('pointerdown', press, true);
			box.removeEventListener('dragstart', drag);
			window.removeEventListener('pointerup', letGo, true);
			window.removeEventListener('pointercancel', letGo, true);
			window.removeEventListener('pointermove', moved, true);
			window.removeEventListener('dragend', dropped, true);
		};
	}
}
