import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { toasts } from '$lib/shell/toasts.svelte';
import { drilldown } from './drilldown.svelte';
import DrilldownPage from './DrilldownPage.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const writeText = vi.fn<(text: string) => Promise<void>>();

beforeEach(() => {
	writeText.mockReset();
	Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
	vi.spyOn(toasts, 'show').mockReturnValue(1);
	/* The button is drawn only where a page gives it a place, so it is pressed on one. */
	drilldown.open(
		'scan settings',
		createRawSnippet(() => ({ render: () => '<p>rows</p>' })),
		'Edit'
	);
	drawn = mount(DrilldownPage, {
		target: document.body,
		props: { behind: 'Tasks' }
	}) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	drilldown.close();
	Reflect.deleteProperty(navigator, 'clipboard');
});

const press = () =>
	document.querySelector<HTMLButtonElement>('button[aria-label="Copy settings path"]')!.click();

it('copies where the page is, and says so', async () => {
	writeText.mockResolvedValue(undefined);
	press();

	await vi.waitFor(() =>
		expect(toasts.show).toHaveBeenCalledExactlyOnceWith('Settings path copied')
	);
	expect(writeText).toHaveBeenCalledExactlyOnceWith('Settings > scan settings > Edit');
});

it('says a path that could not be copied', async () => {
	writeText.mockRejectedValue(new Error('refused'));
	press();

	await vi.waitFor(() =>
		expect(toasts.show).toHaveBeenCalledExactlyOnceWith("Sift couldn't copy the settings path", {
			tone: 'error'
		})
	);
});
