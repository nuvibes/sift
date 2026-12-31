import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { ApiError } from '$lib/api/client';
import { reactiveProps } from '$lib/design/testing.svelte';
import { savedSearches } from '$lib/search/saved-searches.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import KeepFilter from './KeepFilter.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const box = () => document.querySelector<HTMLInputElement>('#keep-filter input');

function draw() {
	const props = reactiveProps({
		open: true,
		query: 'tags=beach',
		subject: 'asset' as const,
		chips: createRawSnippet(() => ({ render: () => '<span>beach</span>' }))
	});
	drawn = mount(KeepFilter, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	return props;
}

function type(name: string): void {
	box()!.value = name;
	box()!.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

const send = () => document.querySelector<HTMLFormElement>('#keep-filter')!.requestSubmit();

it('says a save that failed, and keeps the sheet and the name for another try', async () => {
	const save = vi.spyOn(savedSearches, 'save').mockRejectedValueOnce(new Error('no answer'));
	const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
	const props = draw();
	type('harbor clips');

	send();
	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith("Sift couldn't save that filter. Try again.", {
			tone: 'error',
			failure: expect.anything()
		})
	);
	flushSync();
	expect(props.open).toBe(true);
	expect(box()!.value).toBe('harbor clips');

	save.mockResolvedValueOnce();
	send();
	await vi.waitFor(() => expect(props.open).toBe(false));
	expect(save).toHaveBeenCalledTimes(2);
	expect(show).toHaveBeenLastCalledWith('Saved as "harbor clips" in the Filter panel');
});

it("says the server's own sentence for a filter it refused", async () => {
	vi.spyOn(savedSearches, 'save').mockRejectedValueOnce(
		new ApiError(409, 'You have 200 saved filters.', undefined, undefined, false, true)
	);
	const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
	draw();
	type('harbor clips');

	send();
	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith('You have 200 saved filters.', {
			tone: 'error',
			failure: expect.anything()
		})
	);
});
