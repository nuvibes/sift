/* Which layer a keystroke belongs to.
 *
 * One line of code and it is worth a file, because the obvious alternative to it reads better and
 * is wrong. Asking whether focus is inside this panel fails: a sheet puts focus back on whatever
 * opened it, and it does so while the Escape is still being delivered, so by the time the window
 * hears the keystroke focus is already back on a button inside the panel and the test says "mine"
 * on the exact keystroke it exists to refuse.
 *
 * What is left is a fact about the EVENT rather than about the document, and these are the two
 * states it can be in.
 */

import { expect, it, onTestFinished, vi } from 'vitest';

import { answerEscape, keystrokeIsUnanswered } from './layers';

it('claims a keystroke nothing above has answered', () => {
	const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });

	expect(keystrokeIsUnanswered(escape)).toBe(true);
});

it('gives up a keystroke a layer above has already answered', () => {
	// A sheet that answers Escape calls preventDefault on it. It listens on the DOCUMENT and this
	// runs on the WINDOW, so the document is always reached first, which is what makes this
	// reliable rather than a race.
	const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });
	escape.preventDefault();

	expect(keystrokeIsUnanswered(escape)).toBe(false);
});

it('answers Escape after what is above and before what is under, whoever listened first', () => {
	const under = vi.fn((event: KeyboardEvent) => keystrokeIsUnanswered(event));
	window.addEventListener('keydown', under);
	const answered = vi.fn();
	const stop = answerEscape(answered);
	const above = (event: KeyboardEvent) => event.preventDefault();
	document.addEventListener('keydown', above);
	onTestFinished(() => {
		window.removeEventListener('keydown', under);
		document.removeEventListener('keydown', above);
	});
	const press = (key = 'Escape') =>
		document.body.dispatchEvent(
			new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
		);

	press();
	expect(answered, 'it took a keystroke meant for the layer above').not.toHaveBeenCalled();
	document.removeEventListener('keydown', above);
	press('a');
	expect(answered).not.toHaveBeenCalled();
	press();
	expect(answered).toHaveBeenCalledOnce();
	expect(under).toHaveLastReturnedWith(false);

	stop();
	press();
	expect(answered).toHaveBeenCalledOnce();
	expect(under).toHaveLastReturnedWith(true);
});

it('reads the event and never the document, so an open sheet does not change the answer', () => {
	// The tempting rule is "is focus inside me". Focus is on a button in the panel at the moment the
	// window hears the keystroke, whichever layer answered it, so it cannot tell the two apart.
	const panel = document.createElement('button');
	document.body.append(panel);
	panel.focus();
	try {
		const answered = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });
		answered.preventDefault();

		expect(keystrokeIsUnanswered(answered)).toBe(false);
	} finally {
		panel.remove();
	}
});
