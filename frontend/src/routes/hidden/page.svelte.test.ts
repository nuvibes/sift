/* Hidden, for somebody with no PIN yet. */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import Page from './+page.svelte';
import { HIDDEN_REACH } from '$lib/library/sharing-marks';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';

let host: HTMLElement | undefined;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	vaultPrompt.creating = null;
	vaultPrompt.asking = false;
	vault.loaded = false;
	vault.pinSet = false;
	vi.restoreAllMocks();
});

function render(): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(Page, { target: host });
	flushSync();
	return host;
}

describe('arriving at Hidden', () => {
	it('asks for a PIN immediately when there is none', () => {
		vault.loaded = true;
		vault.pinSet = false;

		const page = render();

		expect(vaultPrompt.creating).toBe('first');
		expect(page.textContent).toContain('Create a PIN');
	});

	it('asks nothing of somebody who has a PIN until they press', () => {
		vault.loaded = true;
		vault.pinSet = true;

		const page = render();

		expect(vaultPrompt.creating).toBeNull();
		expect(vaultPrompt.asking).toBe(false);
		expect(page.textContent).toContain('Unlock');
	});
});

describe('Hidden while it is locked', () => {
	it("is the screen's own title over an empty page, its glyph in the empty page's disc", () => {
		vault.loaded = true;
		vault.pinSet = true;

		const page = render();

		expect(page.querySelector('h1')?.textContent?.trim()).toContain('Hidden');
		expect(page.querySelector('.empty .glyph')).not.toBeNull();
		expect(page.textContent).toContain('Enter your PIN to see your hidden files.');
		expect(page.textContent).toContain(HIDDEN_REACH);
	});
});

describe('Hidden before it is known whether there is a PIN', () => {
	it('says it is loading and names no PIN, then says what is true', async () => {
		let answer!: () => void;
		vi.spyOn(vault, 'load').mockReturnValue(new Promise((yes) => (answer = yes)));

		const page = render();
		expect(page.textContent).not.toContain('PIN');
		expect(page.querySelector('.empty[aria-busy="true"]')).not.toBeNull();
		expect(page.querySelector('.empty button')).toBeNull();

		vault.loaded = true;
		answer();
		await Promise.resolve();
		flushSync();
		expect(page.textContent).toContain('Create a PIN to start hiding');
		expect(page.textContent).not.toContain('Enter your PIN to see your hidden files');
	});

	it('says so when it could not be read, rather than loading for ever', async () => {
		vi.spyOn(vault, 'load').mockRejectedValue(new Error('gone'));

		const page = render();
		await vi.waitFor(() => {
			flushSync();
			expect(page.querySelector('[role="alert"]')?.textContent).toContain(
				"Sift couldn't load Hidden."
			);
		});
		expect(page.querySelector('[aria-busy="true"]')).toBeNull();
	});
});
