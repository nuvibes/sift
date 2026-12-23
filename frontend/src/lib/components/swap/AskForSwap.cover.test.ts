/* The question before a request for a swap: nothing is sent until it is answered. */
import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { swapAsk } from '$lib/swap/ask.svelte';
import { REQUEST_WORDS } from '$lib/swap/requests';
import { words } from '$lib/design/testing.svelte';
import AskForSwap from './AskForSwap.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	swapAsk.open = false;
	flushSync();
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

it('is sent by its own press', () => {
	const send = vi.spyOn(swapAsk, 'send').mockResolvedValue(undefined);
	drawn = mount(AskForSwap, { target: document.body }) as Record<string, unknown>;
	swapAsk.files(['a1'], () => 'reed.mp4');
	flushSync();
	const press = document.querySelector<HTMLButtonElement>('[role="alertdialog"] .confirm')!;
	expect(words(press)).toBe(REQUEST_WORDS.ask);
	expect(send).not.toHaveBeenCalled();

	press.click();

	expect(send).toHaveBeenCalledOnce();
});
