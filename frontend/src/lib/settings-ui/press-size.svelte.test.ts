/* One press height, decided by what holds the press: every press is the default size, a settings
 * row's, a form's and a dialog's alike, and only a holder that is itself small gives the small
 * one to what it draws. */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it } from 'vitest';

import Probe from './PressSizeProbe.test.svelte';

let drawn: ReturnType<typeof mount> | undefined;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
});

function sizeOf(press: string): string {
	const button = document.querySelector(`[data-press="${press}"]`);
	expect(button, `no press ${press}`).not.toBeNull();
	return button!.classList.contains('small') ? 'small' : 'medium';
}

it('draws each press at the size its holder gives it', () => {
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Probe, { target: host });
	flushSync();

	expect(sizeOf('row'), "a settings row's press is the default size").toBe('medium');
	expect(sizeOf('row-submit')).toBe('medium');
	expect(sizeOf('form-body')).toBe('medium');
	expect(sizeOf('cancel')).toBe('medium');
	expect(sizeOf('submit')).toBe('medium');
	expect(sizeOf('kept'), 'a holder kept small gives the small size').toBe('small');
	expect(sizeOf('dialog'), 'a dialog starts again').toBe('medium');
	expect(sizeOf('alone')).toBe('medium');

	const chooser = [...host.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === 'Choose a file'
	);
	expect(chooser?.classList.contains('medium'), 'the file chooser in a row').toBe(true);

	const splits = [...host.querySelectorAll('.split')];
	expect(splits).toHaveLength(2);
	const [beside, kept] = splits.map((split) => [...split.querySelectorAll('button')]);
	expect(beside.every((half) => half.classList.contains('medium'))).toBe(true);
	expect(kept.length).toBe(2);
	expect(
		kept.every((half) => half.classList.contains('small')),
		"a split's halves are one height"
	).toBe(true);
});
