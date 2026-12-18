/* Enter in a one-line box finishes the sheet it is in, as it would in a form: every dialog is a
 * `Modal`, so one that takes a name and has one act to finish it answers Enter without asking. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import RenameDialog from '$lib/components/entity/RenameDialog.svelte';
import Probe from './EnterProbe.test.svelte';

let instance: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
});

function enter(target: Element, init: KeyboardEventInit = {}): KeyboardEvent {
	const event = new KeyboardEvent('keydown', {
		key: 'Enter',
		bubbles: true,
		cancelable: true,
		...init
	});
	target.dispatchEvent(event);
	flushSync();
	return event;
}

function probe(shape: 'sheet' | 'destructive', disabled = false) {
	const onact = vi.fn();
	instance = mount(Probe, { target: document.body, props: { shape, onact, disabled } });
	flushSync();
	return onact;
}

describe('Enter in a one-line box', () => {
	it('saves a rename, the way pressing Save does', () => {
		const onconfirm = vi.fn();
		instance = mount(RenameDialog, {
			target: document.body,
			props: {
				open: true,
				named: 'Beach',
				consequence: 'Renamed.',
				value: 'Shore',
				maxlength: 80,
				onconfirm
			}
		});
		flushSync();

		enter(document.querySelector('input')!);

		expect(onconfirm).toHaveBeenCalledOnce();
	});

	it('saves nothing while the name is empty, since Save cannot be pressed either', () => {
		const onconfirm = vi.fn();
		instance = mount(RenameDialog, {
			target: document.body,
			props: {
				open: true,
				named: 'Beach',
				consequence: 'Renamed.',
				value: ' ',
				maxlength: 80,
				onconfirm
			}
		});
		flushSync();

		enter(document.querySelector('input')!);

		expect(onconfirm).not.toHaveBeenCalled();
	});

	it("presses a sheet's one primary act", () => {
		const onact = probe('sheet');

		const event = enter(document.querySelector('#one-line')!);

		expect(onact).toHaveBeenCalledOnce();
		expect(event.defaultPrevented).toBe(true);
	});

	it('does nothing while an input method is still composing a word', () => {
		const onact = probe('sheet');

		enter(document.querySelector('#one-line')!, { isComposing: true });

		expect(onact).not.toHaveBeenCalled();
	});

	it('does nothing with a modifier held', () => {
		const onact = probe('sheet');

		enter(document.querySelector('#one-line')!, { shiftKey: true });
		enter(document.querySelector('#one-line')!, { ctrlKey: true });

		expect(onact).not.toHaveBeenCalled();
	});

	it('does nothing while the act is switched off', () => {
		const onact = probe('sheet', true);

		enter(document.querySelector('#one-line')!);

		expect(onact).not.toHaveBeenCalled();
	});

	it('never answers a destructive question', () => {
		const onact = probe('destructive');

		enter(document.querySelector('#one-line')!);

		expect(onact).not.toHaveBeenCalled();
	});
});

describe('Enter in a multi-line box', () => {
	it('is a new line, never the act', () => {
		const onact = probe('sheet');

		const event = enter(document.querySelector('#many-lines')!);

		expect(onact).not.toHaveBeenCalled();
		expect(event.defaultPrevented).toBe(false);
	});
});

describe('Escape', () => {
	it('still closes the sheet without the act', () => {
		const onact = probe('sheet');

		document
			.querySelector('#one-line')!
			.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		flushSync();

		expect(onact).not.toHaveBeenCalled();
	});
});
