import { getContext, setContext } from 'svelte';

const KEY = Symbol('sift.stage');

interface StageHandle {
	readonly element: HTMLElement | null;
	readonly isFullscreen: boolean;
	readonly showing: boolean;
	toggleFullscreen(): void;
	wake(): void;
	hold(event?: PointerEvent): void;
	plays(on: boolean): void;
	readonly alone: boolean;
	aside(): void;
	keep(up: boolean): void;
}

export function setStage(handle: StageHandle): void {
	setContext(KEY, handle);
}

export function getStage(): StageHandle | null {
	return getContext<StageHandle | undefined>(KEY) ?? null;
}
