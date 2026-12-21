// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A tile's words are not cut through by the card's edge. Where they run past it, parts are given
 * up whole, the least first: the fact sentence, the context line, then the other figures (the
 * Stats page a tile opens says them all). Measured, so it holds for words of any length.
 */

const CUT = 'data-cut';

/** Whether the card's edge cuts the words. */
export function runsOver(words: HTMLElement): boolean {
	const card = words.closest<HTMLElement>('.card');
	if (card === null) return false;
	const room = card.getBoundingClientRect();
	const said = words.getBoundingClientRect();
	return said.bottom > room.bottom + 1 || said.top < room.top - 1;
}

/**
 * Give up, in the order of `least`, the parts that do not fit; measured again whenever the card
 * changes size. `least`: selectors inside the words, the first given up first; none: nothing.
 */
export function shedToFit(words: HTMLElement, least: readonly string[]) {
	if (least.length === 0 || typeof ResizeObserver === 'undefined') return {};
	const fit = () => {
		const parts = least.flatMap((one) => [...words.querySelectorAll<HTMLElement>(one)]);
		for (const part of parts) part.removeAttribute(CUT);
		for (const part of parts) {
			if (!runsOver(words)) return;
			part.setAttribute(CUT, '');
		}
	};
	const watched = new ResizeObserver(fit);
	const card = words.closest<HTMLElement>('.card');
	if (card !== null) watched.observe(card);
	watched.observe(words);
	fit();
	return {
		destroy() {
			watched.disconnect();
		}
	};
}
