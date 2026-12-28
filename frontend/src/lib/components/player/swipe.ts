// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * The readers of a touch stroke: a quick straight one down a sheet's head puts it away, read as it
 * ends; one up, down or across the viewer carries it with the finger. Never from a control.
 */
import type { Attachment } from 'svelte/attachments';

import { move } from '$lib/shell/motion.svelte';

/** In CSS pixels. */
export const SWIPE_DISTANCE = 56;
const SWIPE_SLANT = 1.5;
/** A slower stroke is a drag somebody may still take back. */
export const SWIPE_TIME = 800;

const CONTROLS =
	'button, a, input, select, textarea, [role="slider"], [role="menu"], .player-bar, .still-control';

type StrokeWay = 'left' | 'right' | 'up' | 'down';

/** Null for too short, too slow, or too slanted. */
export function readStroke(dx: number, dy: number, ms: number): StrokeWay | null {
	if (ms > SWIPE_TIME) return null;
	const across = Math.abs(dx);
	const along = Math.abs(dy);
	const sideways = across >= along;
	const travel = sideways ? across : along;
	const drift = sideways ? along : across;
	if (travel < SWIPE_DISTANCE) return null;
	if (travel < SWIPE_SLANT * drift) return null;
	if (sideways) return dx < 0 ? 'left' : 'right';
	return dy > 0 ? 'down' : 'up';
}

/** A control INSIDE the element; the menu around it does not count. */
function onAControl(node: HTMLElement, target: EventTarget | null): boolean {
	if (!(target instanceof Element)) return false;
	const control = target.closest(CONTROLS);
	return control !== null && node.contains(control);
}

export type SwipeWay = 'next' | 'previous';

interface StrokeTargets {
	live: boolean;
	on: Partial<Record<StrokeWay, () => void>>;
}

/* The click a lifting finger may still produce is swallowed; the element needs `touch-action`. */
export function strokes(targets: () => StrokeTargets): Attachment<HTMLElement> {
	return (node) => {
		type Begun = { x: number; y: number; at: number; pointer: number };
		let start: Begun | null = null;

		const down = (event: PointerEvent) => {
			start = null;
			if (event.pointerType !== 'touch' || !event.isPrimary) return;
			if (!targets().live) return;
			if (onAControl(node, event.target)) return;
			start = {
				x: event.clientX,
				y: event.clientY,
				at: event.timeStamp,
				pointer: event.pointerId
			};
		};

		const up = (event: PointerEvent) => {
			const from = start;
			start = null;
			if (from === null || event.pointerId !== from.pointer) return;
			const way = readStroke(
				event.clientX - from.x,
				event.clientY - from.y,
				event.timeStamp - from.at
			);
			if (way === null) return;
			const go = targets().on[way];
			if (!go) return;
			swallowNextClick(node);
			go();
		};

		const cancel = () => {
			start = null;
		};

		node.addEventListener('pointerdown', down);
		node.addEventListener('pointerup', up);
		node.addEventListener('pointercancel', cancel);
		return () => {
			node.removeEventListener('pointerdown', down);
			node.removeEventListener('pointerup', up);
			node.removeEventListener('pointercancel', cancel);
		};
	};
}

/** Before a finger has gone this far it may still be a tap. */
const CARRY_BEGINS = 10;
/** The share of the screen past which what is let go of goes on, however slowly it went. */
const CARRY_SHARE = 1 / 3;
/** How far back from its furthest a finger comes to have changed its mind. */
export const TAKEN_BACK = 24;
/** What a finger's travel is worth where nothing comes with it. */
const NOTHING_THERE = 0.3;

interface Carried {
	along: number;
	across: number;
	/** The furthest it went the way it is going. */
	reach: number;
	ms: number;
}

/** Whether what is let go of goes on the way it was carried: far enough, or a flick, not taken back. */
export function goesOn({ along, across, reach, ms }: Carried, enough: number): boolean {
	const far = Math.abs(along);
	if (reach - far > TAKEN_BACK) return false;
	const flick = readStroke(along, across, ms);
	return far >= enough || flick === 'left' || flick === 'right';
}

/** On to a file, out of the viewer, or to what is known about the file. */
type Landing = SwipeWay | 'close' | 'info';

export interface SwipeTargets {
	live: boolean;
	/** Whether there is a file that way. */
	next: boolean;
	previous: boolean;
	/** Whether there is anything known about the file to open. */
	info: boolean;
	/** Where the finger has carried the file to, in pixels from where it began. */
	follow: (x: number, y: number) => void;
	/** Let go, null for back where it was. */
	land: (way: Landing | null) => void;
}

const STEPS_ATTRIBUTE = 'data-steps';

/**
 * The file under the finger: up is next and down previous, right puts the viewer away and left opens
 * what is known about the file.
 * The element needs `touch-action: none`, or the browser takes the finger for a scroll.
 */
export function swipeBetween(targets: () => SwipeTargets): Attachment<HTMLElement> {
	return (node) => {
		type Held = { x: number; y: number; at: number; pointer: number };
		let held: Held | null = null;
		let axis: 'x' | 'y' | null = null;
		let reach = 0;

		const down = (event: PointerEvent) => {
			if (event.pointerType !== 'touch') return;
			/* A second finger is a pinch, and what the first had carried goes back. */
			if (!event.isPrimary) return drop();
			held = null;
			axis = null;
			reach = 0;
			if (!targets().live || onAControl(node, event.target)) return;
			held = {
				x: event.clientX,
				y: event.clientY,
				at: event.timeStamp,
				pointer: event.pointerId
			};
		};

		/** How far the finger has gone along the axis it took, and off it; null before it took one. */
		const carried = (event: PointerEvent): Carried | null => {
			if (held === null || event.pointerId !== held.pointer) return null;
			const x = event.clientX - held.x;
			const y = event.clientY - held.y;
			if (axis === null) {
				if (Math.max(Math.abs(x), Math.abs(y)) < CARRY_BEGINS) return null;
				axis = Math.abs(x) > Math.abs(y) ? 'x' : 'y';
			}
			const [along, across] = axis === 'x' ? [x, y] : [y, x];
			reach = Math.max(reach, Math.abs(along));
			return { along, across, reach, ms: event.timeStamp - held.at };
		};

		const move = (event: PointerEvent) => {
			const now = carried(event);
			if (now === null) return;
			const { next, previous, follow } = targets();
			/* The way to what is known opens a sheet, so the picture only leans that way. */
			const comes = axis === 'x' ? now.along > 0 : now.along < 0 ? next : previous;
			const gone = comes ? now.along : now.along * NOTHING_THERE;
			if (axis === 'x') follow(gone, 0);
			else follow(0, gone);
		};

		const up = (event: PointerEvent) => {
			const now = carried(event);
			const took = axis;
			if (event.pointerId === held?.pointer) held = null;
			if (now === null) return;
			swallowNextClick(node);
			const { next, previous, info, land } = targets();
			const forth = now.along < 0;
			const across = took === 'x';
			const there = across ? !forth || info : forth ? next : previous;
			const screen = across ? window.innerWidth : window.innerHeight;
			if (!there || !goesOn(now, screen * CARRY_SHARE)) return land(null);
			if (across) land(forth ? 'info' : 'close');
			else land(forth ? 'next' : 'previous');
		};

		const drop = () => {
			if (held !== null && axis !== null) targets().land(null);
			held = null;
		};

		node.setAttribute(STEPS_ATTRIBUTE, '');
		node.addEventListener('pointerdown', down);
		node.addEventListener('pointermove', move);
		node.addEventListener('pointerup', up);
		node.addEventListener('pointercancel', drop);
		return () => {
			node.removeAttribute(STEPS_ATTRIBUTE);
			node.removeEventListener('pointerdown', down);
			node.removeEventListener('pointermove', move);
			node.removeEventListener('pointerup', up);
			node.removeEventListener('pointercancel', drop);
		};
	};
}

export const STEP_TRAVEL = 24;

/**
 * A file stepped to by a key arrives from its own side, at `fast`; reduced motion fades. One a
 * finger carried is already there (`Pages`).
 */
export function stepArrival(within: Element | null, way: SwipeWay): Promise<void> {
	const box = within?.querySelector(`[${STEPS_ATTRIBUTE}]`) ?? null;
	if (box === null) return Promise.resolve();
	const from = way === 'next' ? STEP_TRAVEL : -STEP_TRAVEL;
	/* The ending style is removed: a leftover transform re-anchors fixed children. */
	const settle = () => {
		(box as HTMLElement).style.removeProperty('transform');
		(box as HTMLElement).style.removeProperty('opacity');
	};
	return move(box, { y: [from, 0], opacity: [0, 1] }, { pace: 'fast' }).then(settle, settle);
}

const CLICK_AFTER_STROKE_MS = 400;

function swallowNextClick(node: HTMLElement): void {
	const stop = (event: Event) => {
		event.stopPropagation();
		event.preventDefault();
	};
	node.addEventListener('click', stop, { capture: true, once: true });
	setTimeout(
		() => node.removeEventListener('click', stop, { capture: true }),
		CLICK_AFTER_STROKE_MS
	);
}
