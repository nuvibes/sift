import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const wire = vi.hoisted(() => ({ fetchSettings: vi.fn(), saveSettings: vi.fn() }));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	...wire
}));

import Insights from './Insights.svelte';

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

it('saves the one recap whose switch was pressed', async () => {
	wire.saveSettings.mockResolvedValue(undefined);
	wire.fetchSettings.mockResolvedValue([
		{
			name: 'Insights',
			settings: ['day', 'week'].map((period) => ({
				key: `insights.recap_${period}`,
				value: true,
				default: true,
				label: `a recap of each ${period}`
			}))
		}
	]);
	drawn = mount(Insights, { target: document.body }) as Record<string, unknown>;
	const switches = await until(() => {
		const found = [...document.querySelectorAll<HTMLElement>('[role="switch"]')];
		return found.length === 2 && found;
	});

	switches[1].click();
	flushSync();

	expect(wire.saveSettings).toHaveBeenCalledExactlyOnceWith({ 'insights.recap_week': false });
	expect(switches.map((one) => one.getAttribute('aria-checked'))).toEqual(['true', 'false']);
});
