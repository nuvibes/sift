/*
 * Moving and resizing the corner panel by pointer, kept inside the window at every step. The
 * panel's shape is read once as a gesture starts, so a resize never chases its own frame.
 */

import { mini, resized, type Grip } from '$lib/player/mini.svelte';

type Place = typeof mini.place;

/** The window, as the thing the panel is kept inside, less whatever is drawn above the app. */
export function within() {
	/* The desktop shell's drag strip, where a panel could not be grabbed back. */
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

/** The three pointer handlers a grip or an edge of the panel is given. */
export function panelDrag(shapeOf: () => number | undefined) {
	let gesture: Gesture | null = null;

	function begin(kind: 'move' | Grip, event: PointerEvent) {
		if (event.button !== 0) return;
		/* Never a press on a header button: the header captures the pointer, so the release would go
		   to the header and the button's click would never happen. */
		if ((event.target as HTMLElement | null)?.closest('button')) return;
		gesture = {
			kind,
			x: event.clientX,
			y: event.clientY,
			place: { ...mini.place },
			shape: kind === 'move' ? undefined : (mini.shape ?? shapeOf())
		};
		// So a fast drag that outruns the panel does not stop when it leaves it.
		(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
		event.preventDefault();
	}

	/** Where the panel would be, given how far the pointer has come since the gesture began. */
	function reached(event: PointerEvent, from: Gesture) {
		const acrossBy = event.clientX - from.x;
		const downBy = event.clientY - from.y;
		return from.kind === 'move'
			? { ...from.place, x: from.place.x + acrossBy, y: from.place.y + downBy }
			: resized(from.place, from.kind, acrossBy, downBy, from.shape);
	}

	function drag(event: PointerEvent) {
		if (!gesture) return;
		// Stored only at the end: a synchronous write per pointer event would stall the drag.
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
