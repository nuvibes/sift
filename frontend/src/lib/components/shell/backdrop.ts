import { getContext, setContext } from 'svelte';

const WHAT_THE_SCREEN_STANDS_ON = Symbol('sift:backdrop');

interface ScreenBackdrop {
	stand: (picture: string | null) => void;
}

export function ownsTheBackdrop(backdrop: ScreenBackdrop): void {
	setContext(WHAT_THE_SCREEN_STANDS_ON, backdrop);
}

export function theBackdrop(): ScreenBackdrop {
	return getContext<ScreenBackdrop | undefined>(WHAT_THE_SCREEN_STANDS_ON) ?? { stand: () => {} };
}
