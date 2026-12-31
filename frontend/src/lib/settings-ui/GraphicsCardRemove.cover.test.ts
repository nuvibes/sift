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

const dialog = () => document.querySelector<HTMLElement>('[role="alertdialog"]');

function draw(bytes = 1_300_000_000): HTMLButtonElement {
	const card = new GraphicsCardState();
	card.accel = { installed: true, download_bytes: bytes } as Card;
	drawn = mount(GraphicsCardRemove, {
		target: document.body,
		props: { card }
	}) as Record<string, unknown>;
	flushSync();
	return [...document.querySelectorAll('button')].find((one) => words(one) === COPY.remove.action)!;
}

/** Press Delete on the row, then answer the question with the button of that class. */
async function answer(row: HTMLButtonElement, which: 'confirm' | 'cancel'): Promise<void> {
	row.click();
	await vi.waitFor(() => {
		flushSync();
		expect(dialog()).not.toBeNull();
	});
	dialog()!.querySelector<HTMLElement>(`.${which}`)!.click();
	flushSync();
}

it('asks first, saying what stops using the GPU and how large the download is', async () => {
	const del = vi.spyOn(api, 'del').mockResolvedValue({ installed: false } as never);
	draw().click();
	await vi.waitFor(() => {
		flushSync();
		expect(dialog()).not.toBeNull();
	});

	expect(del).not.toHaveBeenCalled();
	const said = words(dialog()!);
	expect(said).toContain('Delete GPU support?');
	expect(said).toContain(
		'Facial recognition, Smart Search and watermark recognition use the CPU until you download ' +
			'GPU support again. The download is about 1.3 GB.'
	);
	expect(words(dialog()!.querySelector('.confirm')!)).toBe('Delete GPU support');
});

it('leaves the size out where the server gave none', async () => {
	draw(0).click();
	await vi.waitFor(() => {
		flushSync();
		expect(dialog()).not.toBeNull();
	});

	expect(words(dialog()!)).toContain('until you download GPU support again.');
	expect(words(dialog()!)).not.toContain('The download is');
});

it('deletes nothing when the question is canceled', async () => {
	const del = vi.spyOn(api, 'del').mockResolvedValue({ installed: false } as never);
	await answer(draw(), 'cancel');

	await vi.waitFor(() => {
		flushSync();
		expect(dialog()).toBeNull();
	});
	expect(del).not.toHaveBeenCalled();
	expect(document.body.textContent).toContain(COPY.remove.label);
});

it('deletes GPU support once confirmed, and goes once there is none', async () => {
	const del = vi.spyOn(api, 'del').mockResolvedValue({ installed: false } as never);
	await answer(draw(), 'confirm');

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
	await answer(draw(), 'confirm');

	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith(sentence, {
			tone: 'error',
			failure: expect.anything()
		})
	);
	flushSync();
	expect(document.body.textContent).toContain(COPY.remove.label);
});
