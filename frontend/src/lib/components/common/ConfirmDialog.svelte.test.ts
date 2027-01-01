import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import ConfirmDialog from './ConfirmDialog.svelte';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

function render(overrides: Partial<Parameters<typeof ConfirmDialog>[1]> = {}) {
	host = document.createElement('div');
	document.body.append(host);

	const onconfirm = vi.fn();
	const props = reactiveProps({
		open: true,
		title: 'Delete 12 files from disk?',
		consequence: 'This removes them from the disk and cannot be undone.',
		confirmLabel: 'Delete',
		onconfirm,
		...overrides
	});

	mount(ConfirmDialog, { target: host, props });
	flushSync();

	return {
		props,
		onconfirm,
		dialog: document.querySelector('[role="alertdialog"]') as HTMLElement,
		confirm: document.querySelector('.confirm') as HTMLButtonElement,
		cancel: document.querySelector('.cancel') as HTMLElement
	};
}

describe('what it says', () => {
	it('names the consequence, not just the question', () => {
		const { dialog } = render();

		expect(dialog.textContent).toContain('cannot be undone');
	});

	it('folds what else there is to know under More about this, shut', () => {
		const { dialog } = render({ more: 'A later scan finds the file again.' });

		const fold = dialog.querySelector('details') as HTMLDetailsElement;
		expect(fold.open).toBe(false);
		expect(fold.querySelector('summary')?.textContent).toBe('More about this');
		expect(fold.textContent).toContain('A later scan finds the file again.');
	});

	it('names the action on the button rather than saying OK', () => {
		const { confirm } = render();

		expect(confirm.textContent?.trim()).toBe('Delete');
	});

	it('interrupts on purpose, and says so', () => {
		const { dialog } = render();

		expect(dialog).not.toBeNull();
	});
});

describe('confirming', () => {
	it('runs the action and closes', () => {
		const { confirm, onconfirm, props } = render();

		confirm.click();
		flushSync();

		expect(onconfirm).toHaveBeenCalledOnce();
		expect(props.open).toBe(false);
	});
});

describe('cancelling', () => {
	it('does not run the action', () => {
		const { cancel, onconfirm } = render();

		cancel.click();
		flushSync();

		expect(onconfirm).not.toHaveBeenCalled();
	});

	it('closes', () => {
		const { cancel, props } = render();

		cancel.click();
		flushSync();

		expect(props.open).toBe(false);
	});
});

describe('while closed', () => {
	it('is not in the document at all', () => {
		render({ open: false });

		expect(document.querySelector('[role="alertdialog"]')).toBeNull();
	});
});

describe('a non-destructive confirm', () => {
	it('is not dressed as a destructive one', () => {
		const { confirm } = render({ destructive: false, confirmLabel: 'Move' });

		expect(confirm.classList.contains('destructive')).toBe(false);
	});
});
