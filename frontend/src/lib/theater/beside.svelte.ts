/*
 * The foot of a Theater wall, shared by its bar and the Audio player standing at one end of it, so
 * the two are centred together and neither is drawn over the other.
 */
import { theaterAudioEnd, type BarEnd } from '$lib/shell/interface-state.svelte';

interface WallFoot {
	/** From the window's left edge. */
	centre: number;
	/** Above the window's foot. */
	below: number;
	/** 0 where the wall draws no bar. */
	barWide: number;
	barTall: number;
	/** The wall's width past the least its bar is drawn in. */
	spare: number;
}

/** The Audio player's whole form, measured, and the gap (`--space-3`). */
export const FULL_WIDE = 460;
const GAP = 12;

/** Short of room it leaves its picture and the ways up out. */
export function tightAt(spare: number): boolean {
	return spare < FULL_WIDE + GAP;
}

class Beside {
	/** Null while no wall is on the screen. */
	foot = $state<WallFoot | null>(null);
	wide = $state(0);
	dragged = $state(0);
}

export const beside = new Beside();

/**
 * Where a wall's foot is laid out. Read off the layout, never off the box as drawn: a wall on its
 * way back from the full screen is drawn far from its place, and nothing asks again once it lands.
 */
export function footOf(wall: HTMLElement): Pick<WallFoot, 'centre' | 'below'> {
	let left = 0;
	let top = 0;
	for (let at: HTMLElement | null = wall; at; at = at.offsetParent as HTMLElement | null) {
		left += at.offsetLeft + (at === wall ? 0 : at.clientLeft);
		top += at.offsetTop + (at === wall ? 0 : at.clientTop);
	}
	for (let at = wall.parentElement; at; at = at.parentElement) {
		left -= at.scrollLeft;
		top -= at.scrollTop;
	}
	return {
		centre: left + wall.offsetWidth / 2,
		below: window.innerHeight - (top + wall.offsetHeight)
	};
}

/** The end a let-go lands on. */
export function endAt(x: number, centre: number): BarEnd {
	return x < centre ? 'left' : 'right';
}

/** Worn by the Audio player beside the bar: the foot to place it by, its width for the bar. */
export function standsBeside(node: HTMLElement) {
	const seen = new ResizeObserver(() => (beside.wide = node.offsetWidth));
	seen.observe(node);
	beside.wide = node.offsetWidth;
	$effect(() => {
		const foot = beside.foot;
		if (foot === null) return;
		node.style.setProperty('--wall-centre', `${foot.centre}px`);
		node.style.setProperty('--wall-below', `${foot.below}px`);
		node.style.setProperty('--bar-wide', `${foot.barWide}px`);
		node.style.setProperty('--bar-tall', `${foot.barTall}px`);
		node.style.setProperty('--beside-wide', `${beside.wide}px`);
		node.style.setProperty('--dragged', `${beside.dragged}px`);
		node.style.setProperty('--side', theaterAudioEnd() === 'right' ? '1' : '-1');
	});
	return () => {
		seen.disconnect();
		beside.wide = 0;
		beside.dragged = 0;
	};
}
