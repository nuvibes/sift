/*
 * Which layer a keystroke belongs to.
 *
 * ## The fault this exists for
 *
 * A panel that listens for Escape on the WINDOW hears every Escape on the page, including the ones
 * meant for something drawn on top of it. So declining the confirm before a folder is removed
 * would close Settings as well, and the screen somebody was working in would go with it.
 * `stopPropagation` cannot help: a window listener is the last stop, so by the time it runs there
 * is nothing left to stop.
 *
 * ## The rule
 *
 * A sheet that answers Escape calls `preventDefault` on it, on the DOCUMENT, which is reached before
 * the WINDOW this listens on: a keystroke arriving prevented was answered by a layer above.
 *
 * "Is focus inside this panel" is WRONG: a sheet puts focus back on whatever opened it while the
 * Escape is still being delivered, so it says "yes, mine" on the keystroke it exists to refuse.
 */

/** Whether a key event reaching the window still belongs to this panel: a fact about the event. */
export function keystrokeIsUnanswered(event: KeyboardEvent): boolean {
	return !event.defaultPrevented;
}

/**
 * Answers the Escape key for a sheet with layers above it and a frame under it. The document is joined on each
 * keystroke, so it comes last there, whatever opened first.
 */
export function answerEscape(answer: () => void): () => void {
	const last = (event: KeyboardEvent) => {
		if (event.key !== 'Escape' || !keystrokeIsUnanswered(event)) return;
		event.preventDefault();
		answer();
	};
	const join = () => {
		document.removeEventListener('keydown', last);
		document.addEventListener('keydown', last, { once: true });
	};
	window.addEventListener('keydown', join, true);
	return () => {
		window.removeEventListener('keydown', join, true);
		document.removeEventListener('keydown', last);
	};
}
