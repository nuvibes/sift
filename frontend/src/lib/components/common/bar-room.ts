/*
 * What a selection bar gives up as its room runs out: one order at every width and for every
 * screen's verbs, so the bar never scrolls and never cuts a press.
 *
 *   1. the size beside the count
 *   2. the offer's total: "Select 1,000 of 234,448" reads "Select 1,000"
 *   3. the words on the presses: each is its glyph, named by its Label
 *
 * After the last, the count itself is cut short. Measured rather than written against widths,
 * since how much a bar holds is the screen's: the verbs it offers and the count it says.
 */
import { getContext, setContext } from 'svelte';

/** The step at which a press is its glyph alone. */
export const GLYPHS_ALONE = 3;

const ALONE = Symbol('glyphs alone');

/** Tell the presses inside the calling component whether they are drawn as glyphs alone. */
export function giveGlyphsAlone(read: () => boolean): void {
	setContext(ALONE, read);
}

/** What the bar around this press says, or undefined where no bar holds it. */
export function glyphsAlone(): (() => boolean) | undefined {
	return getContext<(() => boolean) | undefined>(ALONE);
}

/**
 * Keeps `data-gives-way` on the bar at the first step whose contents fit, and tells the step. Each
 * step is tried on the element itself, so what is measured is what is drawn; read again when the
 * screen changes width and when anything in the bar changes.
 */
export function givesWay(node: HTMLElement, tell: (step: number) => void): () => void {
	const wear = (step: number): void => node.setAttribute('data-gives-way', String(step));

	function fit(): void {
		let step = 0;
		wear(step);
		while (step < GLYPHS_ALONE && node.scrollWidth > node.clientWidth) wear((step += 1));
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
