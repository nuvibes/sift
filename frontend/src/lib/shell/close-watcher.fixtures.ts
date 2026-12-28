/* A stand-in for the browser's `CloseWatcher`, which jsdom has none of. */
import { vi } from 'vitest';

const live: StandIn[] = [];

function gone(one: StandIn): void {
	const at = live.indexOf(one);
	if (at >= 0) live.splice(at, 1);
}

class StandIn {
	onclose: (() => void) | null = null;

	constructor() {
		live.push(this);
	}

	destroy(): void {
		gone(this);
	}
}

/** Give the browser one. `vi.unstubAllGlobals()` takes it away again. */
export function hasCloseWatcher(): void {
	live.length = 0;
	vi.stubGlobal('CloseWatcher', StandIn);
}

export const watching = () => live.length;

/** Android's Back: true where a layer took it, false where the page would have gone back. */
export function pressBack(): boolean {
	const newest = live.at(-1);
	if (!newest) return false;
	gone(newest);
	newest.onclose?.();
	return true;
}
