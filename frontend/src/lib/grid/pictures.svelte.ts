// quirk: A browser opens about six connections to one address, and a press waits behind the pictures on them
import type { Attachment } from 'svelte/attachments';

export const PICTURES_TOGETHER = 4;

const waiting = new Set<() => void>();
let coming = 0;
let calling = false;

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

function loadsPictures(): boolean {
	return typeof HTMLImageElement !== 'undefined' && 'decode' in HTMLImageElement.prototype;
}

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

export function picture(address: () => string | null | undefined): Attachment<HTMLImageElement> {
	return (element) => {
		const src = $derived(address());
		$effect(() => (src ? load(element, src) : undefined));
	};
}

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
		// quirk: A browser goes on loading a picture taken off the page until its src is removed
		if (asked) element.removeAttribute('src');
		over();
	};
}
