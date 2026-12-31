/* A join pressed before the form is filled in, and a token nothing can be read from. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { pressWithMouse } from '../../../test-setup';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import JoinSwap from './JoinSwap.svelte';

const mocks = vi.hoisted(() => ({
	join: vi.fn(),
	read: vi.fn(),
	canRead: vi.fn(),
	clipboard: vi.fn()
}));

vi.mock('$lib/shell/clipboard', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/shell/clipboard')>()),
	canReadClipboard: mocks.canRead,
	readClipboard: mocks.clipboard
}));

vi.mock('./swap', async (importOriginal) => ({
	...(await importOriginal<typeof import('./swap')>()),
	swapTunnels: async () => [],
	joinSwap: mocks.join,
	readToken: mocks.read
}));
vi.mock('$lib/settings-ui/settings', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings')>()),
	fetchSettingValues: async () => new Map()
}));
vi.mock('$lib/library/destinations.svelte', () => ({
	Destinations: class {
		placed = [{ value: 'f1', label: 'received' }];
		async load(): Promise<void> {}
		follow(): void {}
	}
}));

for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
	if (!(name in Element.prototype)) {
		Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
	}
}

let drawn: Record<string, unknown> | null = null;

beforeEach(() => void mocks.read.mockRejectedValue(new Error('no')));
afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

async function draw(exchange = false) {
	drawn = mount(JoinSwap, {
		target: document.body,
		props: { onjoined: () => {}, exchange }
	}) as Record<string, unknown>;
	await settle();
}

async function paste(token: string) {
	const box = document.querySelector('textarea')!;
	box.value = token;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
}

async function join() {
	document.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
	await settle();
}

const said = () => [...document.querySelectorAll('[role="alert"]')].map((one) => one.textContent);

describe('a join pressed too early', () => {
	it.each([
		[false, 'Swap'],
		[true, 'exchange']
	])('asks for each part in turn, under that part, given %s', async (exchange, noun) => {
		await draw(exchange);

		await paste(' \n ');
		await join();
		expect(said()).toEqual(['Paste the token the other person sent you.']);
		expect(document.querySelector('textarea')!.getAttribute('aria-invalid')).toBe('true');

		await paste('ABCD-EFGH');
		await join();
		expect(said()).toEqual(['Choose a folder for the files you receive.']);

		pressWithMouse(document.querySelector('#swap-folder')!);
		flushSync();
		pressWithMouse(document.querySelector('.ui-select-item')!);
		await settle();
		await join();
		expect(said()).toEqual([`Select a tunnel for the ${noun}.`]);
		// This library has no tunnel, so its chooser is not drawn: said over Join instead, once.
		expect(document.querySelector('#swap-tunnel-guest-error')).toBeNull();

		expect(mocks.join).not.toHaveBeenCalled();
	});
});

it('says nothing about who sent a token that does not read, nor who sent the one before it', async () => {
	mocks.read.mockResolvedValueOnce({
		device_id: 'abcd1234',
		device_name: null,
		expires: Date.now() / 1000 + 7200,
		swapped_before: 0
	});
	await draw();
	await paste('ABCD-EFGH');
	await vi.waitFor(() => {
		flushSync();
		expect(document.body.textContent).toContain('From ABCD-1234');
	});

	await paste('ABCD');
	await vi.waitFor(() => expect(mocks.read).toHaveBeenLastCalledWith('ABCD'));
	await settle();

	expect(document.body.textContent).not.toContain('From ABCD-1234');
	expect(said()).toEqual([]);
});

describe('the token box on a phone', () => {
	const pastePress = () =>
		[...document.querySelectorAll('button')].find(
			(one) => one.querySelector('.label')?.textContent?.trim() === 'Paste'
		);

	afterEach(() => {
		phoneWidth.yes = false;
	});

	it("keeps the keyboard's own corrections out of a token", async () => {
		await draw();
		const box = document.querySelector('textarea')!;
		expect(box.getAttribute('autocapitalize')).toBe('characters');
		expect(box.getAttribute('autocorrect')).toBe('off');
		expect(box.getAttribute('spellcheck')).toBe('false');
	});

	it('takes the token off the clipboard at a press, and says when there is none', async () => {
		phoneWidth.yes = true;
		mocks.canRead.mockReturnValue(true);
		mocks.clipboard.mockResolvedValueOnce({ text: '', file: null });
		await draw();

		pastePress()!.click();
		await settle();
		expect(said()).toEqual(["Your clipboard doesn't contain a token. Copy the token first."]);

		mocks.clipboard.mockResolvedValueOnce({ text: 'ABCD-EFGH', file: null });
		pastePress()!.click();
		await settle();
		expect(document.querySelector('textarea')!.value).toBe('ABCD-EFGH');
		expect(said()).toEqual([]);
	});

	it.each([
		['the clipboard cannot be read', true, false],
		['the window is wide', false, true]
	])('has no Paste press where %s', async (_, phone, readable) => {
		phoneWidth.yes = phone;
		mocks.canRead.mockReturnValue(readable);
		await draw();
		expect(pastePress()).toBeUndefined();
	});
});
