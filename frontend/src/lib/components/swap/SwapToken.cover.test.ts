/* The token copied, or said not to be, and how long it has waited by a clock of its own. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import SwapToken from './SwapToken.svelte';

const mocks = vi.hoisted(() => ({ copy: vi.fn(), show: vi.fn() }));

vi.mock('$lib/shell/clipboard', () => ({ copyText: mocks.copy }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const START = 1_757_000_000;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.useFakeTimers({ now: START * 1000 });
	drawn = mount(SwapToken, {
		target: document.body,
		props: {
			token: 'ABCD-EFGH',
			sentence: 'what the token gives away',
			since: START - 3600,
			expires: START + 30
		}
	}) as Record<string, unknown>;
	flushSync();
});
afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.resetAllMocks();
});

const copy = () =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === 'Copy')!;

it('is on the clipboard before it is said to be', async () => {
	let land!: (landed: boolean) => void;
	mocks.copy.mockReturnValue(new Promise<boolean>((done) => (land = done)));

	copy().click();
	expect(mocks.copy.mock.calls).toEqual([['ABCD-EFGH']]);
	expect(mocks.show).not.toHaveBeenCalled();

	land(true);
	await vi.advanceTimersByTimeAsync(0);
	expect(mocks.show.mock.calls).toEqual([['Token copied']]);
});

it('says what to do where it could not be copied', async () => {
	mocks.copy.mockResolvedValue(false);

	copy().click();
	await vi.advanceTimersByTimeAsync(0);

	expect(mocks.show.mock.calls).toEqual([
		["The token couldn't be copied. Select the token and copy it yourself.", { tone: 'error' }]
	]);
});

it('says the token has run out as the time passes', async () => {
	expect(words(document.body)).toContain('The token is about to run out.');

	await vi.advanceTimersByTimeAsync(31_000);
	flushSync();

	expect(words(document.body)).toContain('The token has run out.');
});
