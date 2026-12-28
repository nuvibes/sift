/* The frame an asset is shown in, shared between what shows it and what controls it.
 *
 * `MediaStage` owns the box: its size, whether it is fullscreen, and whether the controls have
 * faded out because nobody has moved. The player draws its own bar inside that box and needs three
 * things from it: the element, so a menu can be portalled somewhere that is actually drawn while
 * fullscreen; whether it is fullscreen, so the icon says the right thing; and a way to say "the
 * pointer is on me, do not fade".
 *
 * Passed through context rather than as props, because what needs them is not the stage's direct
 * child: it is whatever the caller put inside, at whatever depth.
 */

import { getContext, setContext } from 'svelte';

const KEY = Symbol('sift.stage');

interface StageHandle {
	/** The element the browser draws when fullscreen. Null before it is mounted. */
	readonly element: HTMLElement | null;
	/** Whether that element is currently the fullscreen one. Follows the browser, never leads it. */
	readonly isFullscreen: boolean;
	/**
	 * Whether the controls are on screen, or have faded out because nobody is doing anything.
	 *
	 * Anything the bar opens (a menu, a popover) goes when the bar goes. One clock, asked.
	 */
	readonly showing: boolean;
	/** Go fullscreen, or come back out. */
	toggleFullscreen(): void;
	/** Something happened: show the controls and restart the idle clock. */
	wake(): void;
	/** The pointer is on the controls: they stay up until it leaves. */
	hold(event?: PointerEvent): void;
	/** Whether a clip is playing here: only then do a phone's controls go by themselves. */
	plays(on: boolean): void;
	/** Whether a tap put away all there is round the picture. */
	readonly alone: boolean;
	/** Put it away, or back. */
	aside(): void;
	/** A menu the controls opened is up, or has gone: neither clock hides them while one is. */
	keep(up: boolean): void;
}

export function setStage(handle: StageHandle): void {
	setContext(KEY, handle);
}

/** The stage this is being drawn inside, or null when there is none.
 *
 * Null rather than a throw: the player is also rendered on its own page.
 */
export function getStage(): StageHandle | null {
	return getContext<StageHandle | undefined>(KEY) ?? null;
}
