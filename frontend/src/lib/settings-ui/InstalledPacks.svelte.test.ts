/* Settings > Faces: the facial fingerprints files taken in, and removing one with what it
 * brought, its confirm naming what goes and its toast carrying the Undo. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const held = vi.hoisted(() => ({
	list: vi.fn(),
	remove: vi.fn(),
	decided: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/people/fingerprint-packs', () => ({
	installedPacks: held.list,
	removePack: held.remove
}));
vi.mock('$lib/organize/organize.svelte', () => ({ decided: held.decided }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: held.show } }));

import InstalledPacks from './InstalledPacks.svelte';

const STUDIO = {
	id: 'pk',
	name: 'Studio Faces',
	version: '2',
	installed_at: Date.now(),
	waiting: 3,
	faces: 42
};

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	held.list.mockResolvedValue([STUDIO]);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 6; turn += 1) await tick();
	flushSync();
}

async function draw(onchanged = vi.fn()): Promise<HTMLElement> {
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(InstalledPacks, {
		target: host,
		props: { read: 0, onchanged }
	}) as Record<string, unknown>;
	await settle();
	return host;
}

function pressNamed(root: ParentNode, words: string): HTMLButtonElement {
	const button = [...root.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.textContent?.trim() === words
	);
	if (!button) throw new Error(`no ${words} press`);
	return button;
}

function dialog(): HTMLElement {
	const open = document.body.querySelector<HTMLElement>('[role="alertdialog"], [role="dialog"]');
	if (!open) throw new Error('the confirm did not open');
	return open;
}

it('lists each file with what removing it takes out', async () => {
	const host = await draw();

	expect(host.textContent).toContain('Studio Faces');
	expect(host.textContent).toContain(
		'42 faces added to People, 3 people waiting for a matching face'
	);
});

it('draws nothing while no file was imported', async () => {
	held.list.mockResolvedValue([]);
	const host = await draw();

	expect(host.querySelector('button')).toBeNull();
});

it('confirms what goes, removes the file, and offers its Undo on the toast', async () => {
	held.remove.mockResolvedValue({ faces: 42, waiting: 3, decision_id: 'd1' });
	const onchanged = vi.fn();
	const host = await draw(onchanged);
	held.list.mockResolvedValue([]);

	pressNamed(host, 'Remove').click();
	await settle();
	expect(dialog().textContent).toContain(
		'Removing the file also removes the 42 faces this file added to People and the 3 people from this file still waiting for a matching face. People created from the file stay, and you can undo the removal in App History.'
	);
	pressNamed(dialog(), 'Remove').click();
	await settle();

	expect(held.remove).toHaveBeenCalledWith('pk');
	expect(held.decided).toHaveBeenCalledWith('Removed Studio Faces.', 'd1', expect.any(Object));
	expect(onchanged).toHaveBeenCalled();
	expect(host.querySelector('button')).toBeNull();
});

it('says a failed remove', async () => {
	held.remove.mockRejectedValue(new Error('offline'));
	const host = await draw();

	pressNamed(host, 'Remove').click();
	await settle();
	pressNamed(dialog(), 'Remove').click();
	await settle();

	expect(held.decided).not.toHaveBeenCalled();
	expect(held.show).toHaveBeenCalledWith("Couldn't remove that file.", { tone: 'error' });
});
