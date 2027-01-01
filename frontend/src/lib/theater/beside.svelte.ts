import { theaterAudioEnd, type BarEnd } from '$lib/shell/interface-state.svelte';

interface WallFoot {
	centre: number;
	below: number;
	barWide: number;
	barTall: number;
	spare: number;
}

export const FULL_WIDE = 460;
const GAP = 12;

export function tightAt(spare: number): boolean {
	return spare < FULL_WIDE + GAP;
}

class Beside {
	foot = $state<WallFoot | null>(null);
	wide = $state(0);
	dragged = $state(0);
}

export const beside = new Beside();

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

export function endAt(x: number, centre: number): BarEnd {
	return x < centre ? 'left' : 'right';
}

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
