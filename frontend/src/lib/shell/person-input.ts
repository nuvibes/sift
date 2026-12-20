// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A person's own input on this page: a key, a press or touch, a scroll. A page left open sends none
 * of these, which is the point: what the auto-lock counts as somebody being here, and what the
 * in-use beat is sent for. Listened for once, on the window, while anything here listens.
 */

type Listener = () => void;

const listeners = new Set<Listener>();

function heard(): void {
	for (const listener of [...listeners]) listener();
}

/* `scroll` does not bubble and the document never scrolls, so it is caught in the capture phase. */
const SCROLL = { capture: true, passive: true } as const;

function attach(): void {
	window.addEventListener('keydown', heard);
	window.addEventListener('pointerdown', heard);
	window.addEventListener('scroll', heard, SCROLL);
}

function detach(): void {
	window.removeEventListener('keydown', heard);
	window.removeEventListener('pointerdown', heard);
	window.removeEventListener('scroll', heard, SCROLL);
}

/** Be told of every input; returns the way to stop hearing. */
export function onInput(listener: Listener): () => void {
	if (listeners.size === 0) attach();
	listeners.add(listener);
	return () => {
		if (listeners.delete(listener) && listeners.size === 0) detach();
	};
}
