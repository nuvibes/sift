/*
 * A phone's Back closes the newest open layer and leaves the page under it alone.
 *
 * Heard through the browser's `CloseWatcher` (Chrome on Android), so no layer is a step in history.
 * One watcher at a time, for whatever is newest: the browser may group watchers made without a press
 * between them and close them together. Where there is none (Safari), Back stays the page's.
 */
import { tick, untrack } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';

interface Watcher {
	onclose: (() => void) | null;
	destroy(): void;
}

interface Layer {
	open: () => boolean;
	/** What Back does: close it, or step back inside it. A layer that stays open is asked again. */
	close: () => void;
}

/* The open layers, oldest first. */
const standing: Layer[] = [];
let watcher: Watcher | null = null;

function watch(): void {
	const Watch = (globalThis as { CloseWatcher?: new () => Watcher }).CloseWatcher;
	if (!Watch || watcher || standing.length === 0) return;
	watcher = new Watch();
	watcher.onclose = () => {
		watcher = null;
		standing.at(-1)?.close();
		// A closed layer has left `standing` by then; what is still open is watched afresh.
		void tick().then(watch);
	};
}

function stands(layer: Layer): () => void {
	standing.push(layer);
	watch();
	return () => {
		standing.splice(standing.indexOf(layer), 1);
		if (standing.length > 0) return;
		watcher?.destroy();
		watcher = null;
	};
}

/** Call once in a component that draws a layer; it stands while it is open at a phone's width. */
export function closesOnBack(layer: Layer): void {
	$effect(() => {
		if (!phoneWidth.yes || !layer.open()) return;
		return untrack(() => stands(layer));
	});
}
