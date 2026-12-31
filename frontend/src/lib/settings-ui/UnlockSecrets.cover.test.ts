import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { session } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { unlock } from '$lib/shell/unlock.svelte';
import { revealSetting } from './settings-anchor.svelte';
import UnlockSecrets from './UnlockSecrets.svelte';

let locked: boolean;
let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

beforeEach(() => {
	document.body.innerHTML = '<div class="section-body"></div>';
	vi.spyOn(session, 'secretsLocked', 'get').mockImplementation(() => locked);
});

function draw(onunlocked = vi.fn()): () => void {
	drawn = mount(UnlockSecrets, {
		target: document.querySelector('.section-body')!,
		props: { onunlocked }
	}) as Record<string, unknown>;
	flushSync();
	return onunlocked;
}

it('asks for the password while the saved keys are locked, and tells the pane once it is taken', async () => {
	locked = true;
	const take = vi.spyOn(unlock, 'unlock').mockResolvedValue(true);
	const onunlocked = draw();
	expect(document.querySelector('[id="sites.unlock"]')?.textContent).toContain(
		'Unlock your saved keys, cookies and tunnels'
	);
	expect(document.querySelector('.lede')?.textContent).toContain(
		'are locked because Sift restarted'
	);

	const box = document.querySelector<HTMLInputElement>('input[type="password"]')!;
	box.value = 'pebble-7';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
	expect(onunlocked).not.toHaveBeenCalled();
	document.querySelector('form')!.requestSubmit();

	await vi.waitFor(() => expect(onunlocked).toHaveBeenCalledOnce());
	expect(take).toHaveBeenCalledExactlyOnceWith('pebble-7');
});

it('draws nothing while they are open, and tells a search for it so', async () => {
	locked = false;
	const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
	draw();
	expect(document.querySelector('[id="sites.unlock"]')).toBeNull();

	await expect(revealSetting('sites.unlock')).resolves.toBe(false);

	expect(JSON.stringify(show.mock.calls)).toContain('tunnels are already unlocked');
});
