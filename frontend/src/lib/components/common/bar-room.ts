/*
 * What a selection bar gives up as its room runs out, one order at every width, so it never scrolls
 * and no press is cut: the size, then the offer's total, then the words on the presses. The count is
 * cut only after them. Measured, since how much a bar holds is the screen's.
 */
import { getContext, setContext } from 'svelte';

/** The steps a bar may stop at: a phone's with the offer's total gone, a wide one's at glyphs. */
export const OFFER_SHORT = 2;
export const GLYPHS_ALONE = 3;

const ALONE = Symbol('glyphs alone');

/** Tell the presses inside the calling component whether they are glyphs alone. */
export function giveGlyphsAlone(read: () => boolean): void {
	setContext(ALONE, read);
}

/** What the bar around this press says, or undefined where no bar holds it. */
export function glyphsAlone(): (() => boolean) | undefined {
	return getContext<(() => boolean) | undefined>(ALONE);
}

/**
 * Keeps `data-gives-way` at the first step whose contents fit, up to `last`, and tells the step. A
 * phone's bar is always the window's width, so there a part cut short says it is out of room.
 */
export function givesWay(
	node: HTMLElement,
	tell: (step: number) => void,
	last: number = GLYPHS_ALONE
): () => void {
	const cut = (box: Element): boolean => box.scrollWidth > box.clientWidth;
	const short = (): boolean => cut(node) || (last < GLYPHS_ALONE && [...node.children].some(cut));
	const wear = (step: number): void => node.setAttribute('data-gives-way', String(step));

	function fit(): void {
		let step = 0;
		wear(step);
		while (step < last && short()) wear((step += 1));
		tell(step);
	}

	fit();
	const changed = new MutationObserver(fit);
	changed.observe(node, { childList: true, characterData: true, subtree: true });
	const sized = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(fit);
	sized?.observe(node);
	if (node.offsetParent) sized?.observe(node.offsetParent);
	return () => {
		changed.disconnect();
		sized?.disconnect();
		wear(0);
		tell(0);
	};
}
