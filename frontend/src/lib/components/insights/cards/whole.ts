// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A tile's words are not cut through by the card's edge. Where they run past it, parts are given
 * up whole, the least first: the fact sentence, the context line, then the other figures (the
 * Stats page a tile opens says them all). A sentence that is all the card says is never given up:
 * it keeps the lines its room holds. A figure still past the edge is set smaller. Measured, so it
 * holds for words of any length.
 */

const CUT = 'data-cut';
const LINES = '--said-lines';
const TIGHT = 'data-tight';

/** How far the words run past the card's edge. */
function past(words: HTMLElement): number {
	const card = words.closest<HTMLElement>('.card');
	if (card === null) return 0;
	const room = card.getBoundingClientRect();
	const said = words.getBoundingClientRect();
	return Math.max(said.bottom - room.bottom, room.top - said.top);
}

/** Whether the card's edge cuts the words. */
function runsOver(words: HTMLElement): boolean {
	return past(words) > 1;
}

/** Whether what is in the words is taller than they are: beside a picture they are stretched to
 * the card, so their own edge says nothing. */
function overfull(words: HTMLElement): boolean {
	const [first, last] = [words.firstElementChild, words.lastElementChild];
	if (first === null || last === null) return false;
	const drawn = last.getBoundingClientRect().bottom - first.getBoundingClientRect().top;
	const room = words.getBoundingClientRect();
	return drawn > room.bottom - room.top + 1;
}

/** The lines the room holds of a sentence that is all the card says, on the words: the sentence
 * itself is drawn again at the card's second beat. */
function keepLines(words: HTMLElement, sentence: HTMLElement): void {
	words.style.setProperty(LINES, 'none');
	if (!runsOver(words)) return;
	const line = parseFloat(getComputedStyle(sentence).lineHeight);
	const room = sentence.getBoundingClientRect().height - past(words);
	words.style.setProperty(LINES, String(Math.max(1, Math.floor((room + 1) / line))));
}

/**
 * Give up, in the order of `least`, the parts that do not fit; measured again whenever the card
 * changes size. `least`: selectors inside the words, the first given up first; none: nothing.
 */
export function shedToFit(words: HTMLElement, least: readonly string[]) {
	if (least.length === 0 || typeof ResizeObserver === 'undefined') return {};
	const fit = () => {
		const parts = least.flatMap((one) => [...words.querySelectorAll<HTMLElement>(one)]);
		words.style.removeProperty(LINES);
		words.removeAttribute(TIGHT);
		if (parts.length === 1 && words.matches('.quiet')) {
			parts[0].removeAttribute(CUT);
			keepLines(words, parts[0]);
			return;
		}
		for (const part of parts) part.removeAttribute(CUT);
		for (const part of parts) {
			if (!runsOver(words)) break;
			part.setAttribute(CUT, '');
		}
		words.toggleAttribute(TIGHT, runsOver(words) || overfull(words));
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
