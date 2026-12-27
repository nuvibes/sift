import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { words } from '$lib/design/testing.svelte';
import { GraphicsCardState } from './graphics-card-state.svelte';
import { COPY } from './GraphicsCard.search';
import GraphicsCardRemove from './GraphicsCardRemove.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

type Card = NonNullable<GraphicsCardState['accel']>;

function draw(): HTMLButtonElement {
	const card = new GraphicsCardState();
	card.accel = { installed: true } as Card;
	drawn = mount(GraphicsCardRemove, {
		target: document.body,
		props: { card }
	}) as Record<string, unknown>;
	flushSync();
	return [...document.querySelectorAll('button')].find((one) => words(one) === COPY.remove.action)!;
}

it('deletes GPU support when pressed, and goes once there is none', async () => {
	const del = vi.spyOn(api, 'del').mockResolvedValue({ installed: false } as never);
	draw().click();

	expect(del).toHaveBeenCalledExactlyOnceWith('/performance/accelerator');
	await vi.waitFor(() => {
		flushSync();
		expect(document.body.textContent).not.toContain(COPY.remove.label);
	});
});

it.each([
	['its own sentence', new Error('offline'), COPY.remove.failed],
	[
		"the server's sentence",
		new ApiError(409, 'In use.', 'In use.', undefined, false, true),
		'In use.'
	]
])('says %s when the delete is refused, and stays', async (_which, error, sentence) => {
	vi.spyOn(api, 'del').mockRejectedValue(error);
	const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
	draw().click();

	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith(sentence, {
			tone: 'error',
			failure: expect.anything()
		})
	);
	flushSync();
	expect(document.body.textContent).toContain(COPY.remove.label);
});
