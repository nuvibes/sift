/*
 * A phone's wall of cards as one scroll: `CardPaging` holds a run of rows, and this follows the box
 * they scroll in, asks for the rows after or before as an end comes near, and keeps the card on
 * screen where it is when rows join above it. The wall of files has its own (`JoinedWall`), which
 * lays its tiles out by arithmetic; cards are laid out by the stylesheet, so this reads them.
 */

import { tick, untrack } from 'svelte';
import { keptBy, type KeptPlace } from '$lib/components/shell/page-scroll';
import type { CardPaging } from './cards.svelte';

/** How many screenfuls from an end of what is held the rows past it are asked for. */
const AHEAD_SCREENS = 2;

/** How long a scroll rests before the wall says where it is. */
const RESTED_MS = 200;

/** On a child of the wall that is a heading between cards, not a card. */
export const BETWEEN_CARDS = 'data-between-cards';

export function cardsIn(wall: HTMLElement): HTMLElement[] {
	return [...wall.children].filter(
		(one): one is HTMLElement => one instanceof HTMLElement && !one.hasAttribute(BETWEEN_CARDS)
	);
}

/** The first of `cards`, which run down the wall, that `passes`; their number where none does. */
function firstWhere(cards: readonly HTMLElement[], passes: (box: DOMRect) => boolean): number {
	let from = 0;
	let to = cards.length;
	while (from < to) {
		const middle = (from + to) >> 1;
		if (passes(cards[middle].getBoundingClientRect())) to = middle;
		else from = middle + 1;
	}
	return from;
}

/** Follow one wall for as long as it is drawn. Called in an effect; the answer stops it. */
export function joinCards(wall: HTMLElement, area: HTMLElement, paging: CardPaging): () => void {
	let cards: HTMLElement[] = [];
	/* The top card on screen and where it stood, by which the scroll is put right. */
	let seen: { card: HTMLElement; y: number } | null = null;
	/* On the list's first row, where newer ones come in over it rather than out of sight. */
	let onFirstRow = true;
	let resting: ReturnType<typeof setTimeout> | undefined;

	const edge = () => area.getBoundingClientRect().top;
	const yOf = (card: HTMLElement) => card.getBoundingClientRect().top - edge();

	/* A card with a pixel left on screen is not on it: a scroll stops at whole pixels, a row may not. */
	function look(): void {
		if (cards.length === 0 || area.clientHeight <= 0) return;
		const top = edge();
		const bottom = top + area.clientHeight;
		const first = Math.min(
			firstWhere(cards, (box) => box.bottom > top + 1),
			cards.length - 1
		);
		const past = Math.max(
			first + 1,
			firstWhere(cards, (box) => box.top >= bottom)
		);
		seen = { card: cards[first], y: yOf(cards[first]) };
		onFirstRow = paging.offset + first === 0;
		paging.saw(paging.offset + first, past - first);
	}

	function reach(): void {
		if (cards.length === 0 || area.clientHeight <= 0) return;
		const room = area.clientHeight * AHEAD_SCREENS;
		const { bottom } = area.getBoundingClientRect();
		if (yOf(cards[0]) > -room && paging.join('before')) return;
		if (wall.getBoundingClientRect().bottom - bottom < room) paging.join('after');
	}

	function rest(): void {
		if (!paging.arriving && seen) paging.rested(paging.range.offset);
	}

	/* The cards were laid out again: a page asked for is shown from its first row, and under
	   anything else the card on screen stays where it is. */
	function settle(landed: boolean): void {
		cards = cardsIn(wall);
		if (landed && paging.arriving) {
			paging.arriving = false;
			area.scrollTop = paging.offset === 0 || !cards[0] ? 0 : area.scrollTop + yOf(cards[0]);
			look();
			rest();
		} else if (!paging.arriving) {
			if (seen && !onFirstRow && seen.card.isConnected) {
				const by = yOf(seen.card) - seen.y;
				if (Math.abs(by) >= 1) area.scrollTop += by;
			}
			look();
		}
		reach();
	}

	const moved = () => {
		look();
		reach();
		clearTimeout(resting);
		resting = setTimeout(() => {
			rest();
			if (paging.failed) paging.again();
			reach();
		}, RESTED_MS);
	};

	function place(kept: KeptPlace): boolean {
		if (paging.arriving || !cards[0]) return false;
		if (kept.at > 0 && paging.offset === 0 && cards.length <= kept.at) paging.goTo(kept.at);
		else area.scrollTop += yOf(cards[Math.max(0, kept.at - paging.offset)] ?? cards[0]) + kept.past;
		return true;
	}

	$effect(() => {
		if (paging.landings === 0) return;
		/* After the tick: a wall may hand its rows on through an effect of its own. */
		void tick().then(() => wall.isConnected && untrack(() => settle(true)));
	});

	area.addEventListener('scroll', moved, { passive: true });
	const forget = keptBy(area, {
		capture: () => ({ at: paging.range.offset, past: seen ? Math.round(-seen.y) : 0 }),
		place
	});
	const observer =
		typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => settle(false));
	observer?.observe(wall);
	return () => {
		clearTimeout(resting);
		area.removeEventListener('scroll', moved);
		forget();
		observer?.disconnect();
	};
}
