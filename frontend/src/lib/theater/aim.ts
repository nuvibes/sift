import { createAttachmentKey } from 'svelte/attachments';
import type { Attachment } from 'svelte/attachments';
import type { Wall } from '$lib/theater/wall.svelte';

type Aim = number | 'every' | (() => number | 'every');

export type Aiming = {
	onmouseenter: (event?: Event) => void;
	onmouseleave: () => void;
	onfocus: (event?: Event) => void;
	onblur: () => void;
	[key: symbol]: Attachment;
};

// quirk: An element taken out of the page fires no mouseleave
export function aims(wall: Wall, at: Aim): Aiming {
	const me = {};
	let from: EventTarget | null = null;
	const mark = (on: boolean, event?: Event) => {
		from = on ? (event?.currentTarget ?? null) : null;
		if (on) HELD_BY.set(wall, me);
		else if (HELD_BY.get(wall) === me) HELD_BY.delete(wall);
		wall.aiming = on ? (typeof at === 'function' ? at() : at) : null;
	};
	const letGo: Attachment = (node) => () => {
		if (from !== node || HELD_BY.get(wall) !== me) return;
		HELD_BY.delete(wall);
		from = null;
		wall.aiming = null;
	};
	return {
		onmouseenter: (event) => mark(true, event),
		onmouseleave: () => mark(false),
		onfocus: (event) => mark(true, event),
		onblur: () => mark(false),
		[createAttachmentKey()]: letGo
	};
}

const HELD_BY = new WeakMap<Wall, object>();

export function aimsAtChosen(wall: Wall, chosen: () => number): Aim {
	return () => (wall.everyCell ? 'every' : chosen());
}
