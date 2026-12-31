import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const wire = vi.hoisted(() => ({ fetchSettings: vi.fn(), saveSettings: vi.fn() }));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	...wire
}));

import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import Fold from '$lib/components/common/Fold.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { SettingsPanel } from './panel.svelte';

const RESUME = { key: 'player.resume', value: false };
let panel: SettingsPanel;
let pane: Record<string, unknown>;

beforeEach(async () => {
	wire.fetchSettings.mockReset().mockResolvedValue([{ name: 'Playback', settings: [RESUME] }]);
	wire.saveSettings.mockReset();
	/* Built while a pane is being drawn, as every pane builds its own. */
	pane = mount(Fold, {
		target: document.body,
		props: {
			summary: 'a pane',
			children: createRawSnippet(() => ({
				render: () => '<p>rows</p>',
				setup: () => {
					panel = new SettingsPanel();
				}
			}))
		}
	}) as Record<string, unknown>;
	flushSync();
	await panel.load();
});

afterEach(() => {
	void unmount(pane);
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

it('hands over the settings of one section, and none for a section not on offer', () => {
	expect(panel.in('Playback')).toEqual([RESUME]);
	expect(panel.in('Editing')).toEqual([]);
});

describe('a setting that is saved', () => {
	it('shows the new value before the server answers, and the old one again if it is refused', async () => {
		const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
		let refuse: (why: Error) => void = () => {};
		wire.saveSettings.mockReturnValue(new Promise((_, reject) => (refuse = reject)));

		const saving = panel.save('player.resume', true);
		expect(panel.value('player.resume')).toBe(true);
		expect(show).not.toHaveBeenCalled();

		refuse(new Error('no answer'));
		await saving;
		expect(panel.value('player.resume')).toBe(false);
		expect(show).toHaveBeenCalledExactlyOnceWith("Sift couldn't save that setting", {
			tone: 'error',
			failure: expect.anything()
		});
	});
});
