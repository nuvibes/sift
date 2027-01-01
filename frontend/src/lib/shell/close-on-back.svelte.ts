// quirk: A browser may group CloseWatchers made without a press between them and close them together
import { tick, untrack } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';

interface Watcher {
	onclose: (() => void) | null;
	destroy(): void;
}

interface Layer {
	open: () => boolean;
	close: () => void;
}

const standing: Layer[] = [];
let watcher: Watcher | null = null;

function watch(): void {
	const Watch = (globalThis as { CloseWatcher?: new () => Watcher }).CloseWatcher;
	if (!Watch || watcher || standing.length === 0) return;
	watcher = new Watch();
	watcher.onclose = () => {
		watcher = null;
		standing.at(-1)?.close();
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

export function closesOnBack(layer: Layer): void {
	$effect(() => {
		if (!phoneWidth.yes || !layer.open()) return;
		return untrack(() => stands(layer));
	});
}
