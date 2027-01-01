import { mini, resized, type Grip } from '$lib/player/mini.svelte';

type Place = typeof mini.place;

export function within() {
	const chrome = Number.parseFloat(
		getComputedStyle(document.documentElement).getPropertyValue('--window-chrome')
	);
	return {
		width: window.innerWidth,
		height: window.innerHeight,
		top: Number.isFinite(chrome) ? chrome : 0
	};
}

interface Gesture {
	kind: 'move' | Grip;
	x: number;
	y: number;
	place: Place;
	shape?: number;
}

export function panelDrag(shapeOf: () => number | undefined) {
	let gesture: Gesture | null = null;

	function begin(kind: 'move' | Grip, event: PointerEvent) {
		if (event.button !== 0) return;
		if ((event.target as HTMLElement | null)?.closest('button')) return;
		gesture = {
			kind,
			x: event.clientX,
			y: event.clientY,
			place: { ...mini.place },
			shape: kind === 'move' ? undefined : (mini.shape ?? shapeOf())
		};
		(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
		event.preventDefault();
	}

	function reached(event: PointerEvent, from: Gesture) {
		const acrossBy = event.clientX - from.x;
		const downBy = event.clientY - from.y;
		return from.kind === 'move'
			? { ...from.place, x: from.place.x + acrossBy, y: from.place.y + downBy }
			: resized(from.place, from.kind, acrossBy, downBy, from.shape);
	}

	function drag(event: PointerEvent) {
		if (!gesture) return;
		mini.moveTo(reached(event, gesture), within());
	}

	function end(event: PointerEvent) {
		if (!gesture) return;
		mini.settle(reached(event, gesture), within());
		gesture = null;
		(event.currentTarget as HTMLElement).releasePointerCapture?.(event.pointerId);
	}

	return { begin, drag, end };
}
