import { untrack } from 'svelte';
import { clipWasBuilt, previewUrl, rowStillUrl, thumbUrl } from '$lib/entity/art';
import { gridAutoplay } from '$lib/grid/autoplay.svelte';
import type { Grid, GridItem, RowSource } from '$lib/grid/grid.svelte';
import {
	HOVER_RANK,
	PreviewLoader,
	READY_PREVIEW_CAP,
	VIDEO_POOL_CAP,
	VISIBLE_POOL_CAP,
	VideoPool,
	ViewportWatcher
} from '$lib/grid/viewport.svelte';
import { GONE_SAYS } from '$lib/grid/tile-marks.svelte';
import { imports } from '$lib/library/imports.svelte';
import { appearance } from '$lib/theme/appearance.svelte';

export function stillFor(
	item: GridItem,
	source: RowSource,
	fileOf: (item: GridItem) => string
): string | undefined {
	if (item.concealed || !item.thumb) return undefined;
	if (item.still && source?.path) return rowStillUrl(source.path, item);
	return thumbUrl({ id: fileOf(item), art: item.art });
}

type Pictured = Pick<GridItem, 'concealed' | 'thumb' | 'unreachable' | 'width'> &
	Partial<Pick<GridItem, 'verdict'>>;

export function stillMissing(item: Pictured): string | undefined {
	if (item.concealed || item.thumb) return undefined;
	if (item.unreachable) return GONE_SAYS;
	if (appearance.importingTiles && imports.busy > 0) return undefined;
	if (item.verdict) return 'No picture';
	return item.width ? 'No thumbnail yet' : 'Not processed yet';
}

export function fileArriving(item: Pictured): boolean {
	return !item.concealed && !item.thumb && !item.unreachable;
}

export class WallMedia {
	readonly onScreen = new Map<string, number>();
	readonly watcher = new ViewportWatcher();
	readonly pool = new VideoPool();
	readonly previews = new PreviewLoader(READY_PREVIEW_CAP, (id) => this.onScreen.has(id));
	hovered = $state<string | null>(null);
	private grid: Grid;
	private fileOf: (item: GridItem) => string;

	constructor(grid: Grid, fileOf: (item: GridItem) => string) {
		this.grid = grid;
		this.fileOf = fileOf;
		$effect(() => {
			void grid.items;
			untrack(() => this.offerClips());
		});
		$effect(() =>
			gridAutoplay.counts(() =>
				this.pool.moving((id) => this.wants(id) && this.previews.urlFor(id) !== undefined)
			)
		);
		$effect(() => {
			void gridAutoplay.mode;
			untrack(() => this.applyAutoplay());
		});
		$effect(() => () => {
			this.watcher.disconnect();
			this.previews.dispose();
		});
	}

	wants(id: string): boolean {
		return gridAutoplay.mode === 'visible' || this.hovered === id;
	}

	playing(id: string): boolean {
		return this.pool.holds(id) && this.wants(id);
	}

	hasPreview(id: string): boolean {
		const item = this.grid.byId.get(id);
		if (item === undefined) return false;
		return clipWasBuilt(item);
	}

	previewFor(id: string): string {
		const item = this.grid.byId.get(id);
		if (item === undefined) return previewUrl({ id });
		return previewUrl({ id: this.fileOf(item), art: item.art });
	}

	observe(element: Element, id: string): () => void {
		const unwatch = this.watcher.watch(element, (visible, ratio) =>
			this.tileVisible(id, visible, ratio)
		);
		return () => {
			unwatch();
			queueMicrotask(() => {
				if (element.isConnected) return;
				this.onScreen.delete(id);
				this.previews.cancel(id);
				this.pool.release(id);
			});
		};
	}

	private tileVisible(id: string, visible: boolean, ratio: number): void {
		if (visible) this.onScreen.set(id, ratio);
		else this.onScreen.delete(id);

		if (!visible) {
			this.previews.cancel(id);
			this.pool.release(id);
			return;
		}

		if (!this.hasPreview(id)) return;
		void this.previews.prefetch(id, this.previewFor(id));
		if (this.wants(id)) this.pool.claim(id, ratio);
	}

	tileHovered(id: string, hovering: boolean): void {
		this.hovered = hovering ? id : this.hovered === id ? null : this.hovered;
		if (hovering) {
			if (!this.hasPreview(id)) return;
			void this.previews.prefetch(id, this.previewFor(id));
			this.pool.claim(id, HOVER_RANK);
		} else if (this.wants(id)) {
			this.pool.claim(id, this.onScreen.get(id) ?? 0);
		} else {
			this.pool.release(id);
		}
	}

	private applyAutoplay(): void {
		const all = gridAutoplay.mode === 'visible';
		this.pool.resize(all ? VISIBLE_POOL_CAP : VIDEO_POOL_CAP);
		this.pool.clear();
		if (!all) return;
		for (const [id, ratio] of this.onScreen) {
			if (!this.hasPreview(id)) continue;
			void this.previews.prefetch(id, this.previewFor(id));
			this.pool.claim(id, ratio);
		}
	}

	private offerClips(): void {
		for (const [id, ratio] of this.onScreen) {
			if (!this.hasPreview(id)) continue;
			void this.previews.prefetch(id, this.previewFor(id));
			if (this.wants(id)) this.pool.claim(id, this.hovered === id ? HOVER_RANK : ratio);
		}
	}

	rearm(): void {
		for (const id of this.onScreen.keys()) {
			if (!this.hasPreview(id)) continue;
			void this.previews.prefetch(id, this.previewFor(id));
		}
	}
}
