import { expect, it, onTestFinished, vi } from 'vitest';

import { answerEscape, keystrokeIsUnanswered } from './layers';

it('claims a keystroke nothing above has answered', () => {
	const escape = new KeyboardEvent('keydown', { key: 'Escape', cancelable: true });

	expect(keystrokeIsUnanswered(escape)).toBe(true);
});

it('gives up a keystroke a layer above has already answered', () => {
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
