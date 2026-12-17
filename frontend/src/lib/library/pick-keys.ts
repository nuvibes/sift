// SPDX-License-Identifier: AGPL-3.0-or-later
/* The keys and presses of a pick of folders inside a panel (`Settings > Folders`): Escape lets go
 * of the pick before the panel hears it, and a Shift press picks a run without dragging the
 * browser's text selection over the rows between. */

import type { TileGesture } from '$lib/components/common/tile-gesture.svelte';

/** The dialog an element sits in, if any. */
function layerOf(node: Element): Element | null {
	return node.closest('[role="dialog"], [role="alertdialog"]');
}

/**
 * Whether the keystroke was aimed at something drawn over the pick: an open menu, or a sheet
 * other than the panel holding the rows. Read from the keystroke's own target while it is being
 * delivered on the document, before the menu or sheet answers it and hands focus back.
 */
export function aboveThePick(event: KeyboardEvent, rows: Element | null): boolean {
	const at = event.target instanceof Element ? event.target : null;
	if (!at || !rows) return false;
	if (at.closest('[role="menu"]')) return true;
	const layer = layerOf(at);
	return layer !== null && !layer.contains(rows);
}

/**
 * The pick's keys, for a listener on the DOCUMENT. The document is reached before the window a
 * panel listens on, and an Escape that let go of the pick is prevented, so the panel stays open
 * (`$lib/shell/layers`): the first Escape lets go, the next closes the panel. A menu or a text
 * box that answered first leaves the pick alone.
 */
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

/** A Shift press in the list picks a run, so it must not also stretch the text selection to it.
 *  For a listener on the list's `mousedown`; a field typed into keeps its own Shift. */
export function keepTextStill(event: MouseEvent): void {
	if (!event.shiftKey || event.button !== 0) return;
	const at = event.target instanceof Element ? event.target : null;
	if (at?.closest('input, textarea, [contenteditable]')) return;
	event.preventDefault();
}
