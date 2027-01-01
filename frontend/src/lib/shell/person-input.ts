// SPDX-License-Identifier: AGPL-3.0-or-later

type Listener = () => void;

const listeners = new Set<Listener>();

function heard(): void {
	for (const listener of [...listeners]) listener();
}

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

export function onInput(listener: Listener): () => void {
	if (listeners.size === 0) attach();
	listeners.add(listener);
	return () => {
		if (listeners.delete(listener) && listeners.size === 0) detach();
	};
}
