// SPDX-License-Identifier: AGPL-3.0-or-later

import type { TileGesture } from '$lib/components/common/tile-gesture.svelte';

function layerOf(node: Element): Element | null {
	return node.closest('[role="dialog"], [role="alertdialog"]');
}

function aboveThePick(event: KeyboardEvent, rows: Element | null): boolean {
	const at = event.target instanceof Element ? event.target : null;
	if (!at || !rows) return false;
	if (at.closest('[role="menu"]')) return true;
	const layer = layerOf(at);
	return layer !== null && !layer.contains(rows);
}

export function pickKeys(
	gesture: TileGesture,
	rows: () => Element | null
): (event: KeyboardEvent) => void {
	return (event) => {
		if (gesture.undoKeys(event)) {
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (event.key !== 'Escape' || aboveThePick(event, rows())) return;
		if (gesture.escaped(event)) event.preventDefault();
	};
}

export function keepTextStill(event: MouseEvent): void {
	if (!event.shiftKey || event.button !== 0) return;
	const at = event.target instanceof Element ? event.target : null;
	if (at?.closest('input, textarea, [contenteditable]')) return;
	event.preventDefault();
}
