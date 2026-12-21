/*
 * How tall a press is where it stands, decided by what holds it rather than by each call site.
 *
 * Every press is the one height, `--control-height`. A holder that is itself small (a toast, a
 * Notice, a row of a dense table, a player's bar, a card's or tile's own presses) gives the small
 * one to what it draws, and `Button` reads it; a press cannot ask for it. The holders are listed in
 * `scripts/lib/press-height.js`, whose gate refuses the small height anywhere else. A surface of
 * its own (a dialog, a popover) starts again, so a holder that opens one does not shrink it.
 */
import { getContext, setContext } from 'svelte';

import type { ButtonSize } from './Button.svelte';

const PRESS_SIZE = Symbol('press size');

/** A size, or a reading of one for a holder whose answer moves (a row that is a card on a phone). */
type GivenSize = ButtonSize | undefined | (() => ButtonSize | undefined);

/** Give every press drawn inside the calling component this size; `undefined` starts again. */
export function givePressSize(size: GivenSize): void {
	setContext(PRESS_SIZE, size);
}

/** What the nearest holder gave, or undefined where nothing did. */
export function pressSize(): GivenSize {
	return getContext<GivenSize>(PRESS_SIZE);
}

/** The size a press is drawn at: the small one only where a holder gave it. Read it in a
 * `$derived`, so a holder whose answer moves moves its presses. */
export function pressSizeFor(given: GivenSize): ButtonSize {
	return (typeof given === 'function' ? given() : given) === 'small' ? 'small' : 'medium';
}
