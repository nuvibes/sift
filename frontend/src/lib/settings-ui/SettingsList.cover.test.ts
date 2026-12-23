import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

const wire = vi.hoisted(() => ({ fetchSettings: vi.fn(), saveSettings: vi.fn() }));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	...wire
}));

import Fold from '$lib/components/common/Fold.svelte';
import { words } from '$lib/design/testing.svelte';
import { needsSetting } from '$lib/tips/greyed';
import { SettingsPanel } from './panel.svelte';
import SettingsList from './SettingsList.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

let pane: Record<string, unknown> | undefined;

afterEach(async () => {
	if (pane) await unmount(pane, { outro: false });
	pane = undefined;
});

/** The settings of a pane being drawn, which is where every pane builds its own. */
function settings(): SettingsPanel {
	let made: SettingsPanel | undefined;
	pane = mount(Fold, {
		target: document.body,
		props: {
			summary: 'a pane',
			children: createRawSnippet(() => ({
				render: () => '<p>rows</p>',
				setup: () => {
					made = new SettingsPanel();
				}
			}))
		}
	}) as Record<string, unknown>;
	flushSync();
	if (!made) throw new Error('the pane was not drawn');
	return made;
}

it('says which setting to turn on before one that hangs off it, until it is on', async () => {
	wire.saveSettings.mockResolvedValue(undefined);
	wire.fetchSettings.mockResolvedValue([
		{
			name: 'Playback',
			settings: [
				{ key: 'one.on', label: 'Remember where you were', value: false, default: false },
				{ key: 'one.loud', label: 'Say so', value: false, default: false }
			]
		}
	]);
	const panel = settings();
	await panel.load();
	drawn = mount(SettingsList, {
		target: document.body,
		props: {
			panel,
			blocks: [{ keys: ['one.on', 'one.loud'], dependsOn: { 'one.loud': 'one.on' } }]
		}
	}) as Record<string, unknown>;
	flushSync();
	const switches = [...document.querySelectorAll<HTMLButtonElement>('[role="switch"]')];
	expect(switches.map((one) => one.disabled)).toEqual([false, true]);

	switches[1].dispatchEvent(
		new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' })
	);
	const why = await until(() => document.querySelector('[role="tooltip"]'));
	expect(words(why)).toContain(needsSetting('Remember where you were'));

	switches[0].click();
	flushSync();
	expect(document.querySelectorAll<HTMLButtonElement>('[role="switch"]')[1].disabled).toBe(false);
	expect(wire.saveSettings).toHaveBeenCalledExactlyOnceWith({ 'one.on': true });
});
