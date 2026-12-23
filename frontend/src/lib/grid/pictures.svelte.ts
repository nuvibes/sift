/*
 * A browser opens about six connections to one address, and a wall asks for hundreds of pictures:
 * left to the browser they take every connection, and a press waits behind them before its own
 * request is even sent. So a wall's pictures take turns, a few on their way together, and one
 * whose element leaves the page gives its turn back and stops loading.
 */
import type { Attachment } from 'svelte/attachments';

/** How many are on their way together, which leaves two connections for everything else. */
export const PICTURES_TOGETHER = 4;

const waiting = new Set<() => void>();
let coming = 0;
let calling = false;

/** After this turn's own work, so a wall being taken down starts none of the pictures it drops. */
function callNext(): void {
	if (calling) return;
	calling = true;
	queueMicrotask(() => {
		calling = false;
		for (const begin of waiting) {
			if (coming >= PICTURES_TOGETHER) return;
			begin();
		}
	});
}

/** Whether pictures load here at all: where none does, none ever answers and gives its turn back. */
function loadsPictures(): boolean {
	return typeof HTMLImageElement !== 'undefined' && 'decode' in HTMLImageElement.prototype;
}

/**
 * Calls `begin` when a picture may be asked for. The caller calls what this returns once the
 * picture has loaded, failed or left the page; calling it again does nothing.
 */
export function pictureTurn(begin: () => void): () => void {
	if (!loadsPictures()) {
		begin();
		return () => {};
	}
	let holding = false;
	const start = () => {
		waiting.delete(start);
		holding = true;
		coming += 1;
		begin();
	};
	waiting.add(start);
	callNext();
	return () => {
		waiting.delete(start);
		if (!holding) return;
		holding = false;
		coming -= 1;
		callNext();
	};
}

/**
 * The address of a wall's `<img>`, given when its turn comes, in place of `src`. Never beside
 * `loading="lazy"`: a picture the browser puts off would keep its turn; `whenNear` says when.
 */
export function picture(address: () => string | null | undefined): Attachment<HTMLImageElement> {
	return (element) => {
		/* Compared as a value, so a row read again with the same picture does not load it again. */
		const src = $derived(address());
		$effect(() => (src ? load(element, src) : undefined));
	};
}

/** Loads one picture on its turn; the call returned stops it. */
function load(element: HTMLImageElement, src: string): () => void {
	let asked = false;
	const over = () => {
		element.removeEventListener('load', over);
		element.removeEventListener('error', over);
		asked = false;
		leave();
	};
	const leave = pictureTurn(() => {
		asked = true;
		element.addEventListener('load', over);
		element.addEventListener('error', over);
		element.src = src;
	});
	return () => {
		// Still on its way: without an address the browser stops loading it.
		if (asked) element.removeAttribute('src');
		over();
	};
}
