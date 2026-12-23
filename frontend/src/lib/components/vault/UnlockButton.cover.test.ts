/* One button that opens Hidden with the PIN and shuts it with nothing. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
import UnlockButton from './UnlockButton.svelte';

let drawn: Record<string, unknown> | null = null;

function reset() {
	Object.assign(vault, { unlocked: false, pinSet: false, loaded: false });
	Object.assign(vaultPrompt, { asking: false, creating: null });
}

beforeEach(reset);
afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	reset();
});

function draw(state: { unlocked: boolean; pinSet: boolean }) {
	Object.assign(vault, { loaded: true, ...state });
	drawn = mount(UnlockButton, { target: document.body }) as Record<string, unknown>;
	flushSync();
	return document.querySelector('button')!;
}

it.each([
	['asks for the PIN', { unlocked: false, pinSet: true }, 'Unlock Hidden', [0, true, null]],
	[
		'asks for a PIN to be made',
		{ unlocked: false, pinSet: false },
		'Create a PIN',
		[0, false, 'first']
	],
	['locks with no question', { unlocked: true, pinSet: true }, 'Lock Hidden', [1, false, null]]
] as const)('%s, and says so first', (_what, state, label, outcome) => {
	const lock = vi.spyOn(vault, 'lock').mockResolvedValue(true);
	const button = draw(state);
	expect(words(button)).toContain(label);

	button.click();

	expect([lock.mock.calls.length, vaultPrompt.asking, vaultPrompt.creating]).toEqual(outcome);
});
