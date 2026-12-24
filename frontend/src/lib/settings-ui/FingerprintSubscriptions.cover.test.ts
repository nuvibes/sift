/* Subscribing to a facial fingerprints file, and the presses beside each subscription: what each
 * sends, what the row then says, and what is said when one is refused. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import type { FingerprintSubscription } from '$lib/people/fingerprint-subscriptions';
import { onRecord } from '$lib/shell/when';
import { COPY } from './Faces.search';
import FingerprintSubscriptions from './FingerprintSubscriptions.svelte';

const WORDS = COPY.subscriptions;

const mocks = vi.hoisted(() => ({
	list: vi.fn(),
	subscribe: vi.fn(),
	pause: vi.fn(),
	check: vi.fn(),
	unsubscribe: vi.fn(),
	decided: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/people/fingerprint-subscriptions', () => ({
	subscriptions: mocks.list,
	subscribe: mocks.subscribe,
	pauseSubscription: mocks.pause,
	checkSubscription: mocks.check,
	unsubscribe: mocks.unsubscribe
}));
vi.mock('$lib/organize/organize.svelte', () => ({ decided: mocks.decided }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const CHECKED = Date.UTC(2026, 8, 17, 9);
const ROW: FingerprintSubscription = {
	id: 'sub-1',
	name: 'Night Shift',
	host: 'faces.example.com',
	paused: false,
	created_at: CHECKED,
	checked_at: CHECKED,
	outcome: 'updated',
	said: null,
	people: 12,
	fresh: 3,
	faces: 30,
	waiting: 4
};

const onchanged = vi.fn();
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await tick();
	flushSync();
}

async function draw(enabled = true) {
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FingerprintSubscriptions, {
		target: host,
		props: { enabled, switchLabel: 'Recognize faces', onchanged }
	});
	await settle();
}

function button(named: string, within: ParentNode = host): HTMLButtonElement {
	const found = [...within.querySelectorAll('button')].find((one) => words(one) === named);
	if (!found) throw new Error(`no button ${named} in: ${document.body.textContent}`);
	return found;
}

async function press(named: string, within: ParentNode = host) {
	button(named, within).click();
	await settle();
}

const box = (id: 'name' | 'address') =>
	[...host.querySelectorAll('label')].find((one) => one.textContent === WORDS[id])!
		.control as HTMLInputElement;

async function subscribeTo(name: string, address: string) {
	for (const [id, text] of [
		['name', name],
		['address', address]
	] as const) {
		box(id).value = text;
		box(id).dispatchEvent(new Event('input', { bubbles: true }));
	}
	flushSync();
	host
		.querySelector('form')
		?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
	await settle();
}

const alerts = () =>
	[...host.querySelectorAll('[role="alert"]')].map((one) => one.textContent?.trim());
const lines = () => [...host.querySelectorAll('li .line')].map((one) => one.textContent?.trim());

beforeEach(() => {
	mocks.list.mockResolvedValue([ROW]);
	for (const done of [mocks.subscribe, mocks.pause, mocks.check]) done.mockResolvedValue(undefined);
	mocks.unsubscribe.mockResolvedValue({ faces: 30, waiting: 4, decision_id: 'd1' });
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('subscribing', () => {
	it('sends the name and address without their spaces, then lists it and empties the boxes', async () => {
		mocks.list.mockResolvedValue([]);
		await draw();
		expect(host.querySelector('.subscriptions')).toBeNull();
		mocks.list.mockResolvedValue([ROW]);

		await subscribeTo(' Night Shift ', ' https://faces.example.com/set ');

		expect(mocks.subscribe).toHaveBeenCalledExactlyOnceWith(
			'Night Shift',
			'https://faces.example.com/set'
		);
		expect([box('name').value, box('address').value]).toEqual(['', '']);
		expect(host.querySelector('li .name')?.textContent).toBe('Night Shift');
	});

	it.each([
		['Night Shift', '  '],
		['  ', 'https://faces.example.com/set']
	])('asks for both and sends nothing for name %j and address %j', async (name, address) => {
		await draw();

		await subscribeTo(name, address);

		expect(alerts()).toEqual([WORDS.needsBoth]);
		expect(mocks.subscribe).not.toHaveBeenCalled();
	});

	it.each([
		['the sentence of the server', new ApiError(422, 'Refused', 'That address is not https.')],
		['its own sentence', new Error('down')]
	])('says %s when refused, and keeps what was typed', async (_what, refusal) => {
		mocks.subscribe.mockRejectedValue(refusal);
		await draw();

		await subscribeTo('Night Shift', 'https://faces.example.com/set');

		expect(alerts()).toEqual([
			refusal instanceof ApiError ? 'That address is not https.' : WORDS.couldNot
		]);
		expect(box('address').value).toBe('https://faces.example.com/set');
		expect(button(WORDS.action).disabled).toBe(false);
	});
});

describe('a subscription', () => {
	it('says what the last check brought and when', async () => {
		await draw();

		expect(lines()).toEqual([
			WORDS.holds('faces.example.com', 12),
			WORDS.said('updated', 3, onRecord(CHECKED / 1000, { inline: true }))
		]);
	});

	it('is paused, says so, and can be resumed', async () => {
		await draw();
		mocks.list.mockResolvedValue([{ ...ROW, paused: true }]);

		await press(WORDS.pause);
		expect(mocks.pause).toHaveBeenLastCalledWith('sub-1', true);
		expect(lines()).toContain(WORDS.paused);

		await press(WORDS.resume);
		expect(mocks.pause).toHaveBeenLastCalledWith('sub-1', false);
	});

	it('is checked on the press, and says it is being checked', async () => {
		await draw();

		await press(WORDS.checkNow);

		expect(mocks.check).toHaveBeenCalledExactlyOnceWith('sub-1');
		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(WORDS.checking('Night Shift'));
	});

	it('says when a press was refused, and claims no check', async () => {
		mocks.check.mockRejectedValue(new Error('down'));
		await draw();

		await press(WORDS.checkNow);

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(WORDS.couldNot, { tone: 'error' });
	});

	it('says which switch Check now waits for, when the pointer rests on it', async () => {
		await draw(false);

		button(WORDS.checkNow).dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));
		const hint = await vi.waitFor(() => {
			flushSync();
			const found = document.querySelector('[role="tooltip"]');
			if (!found) throw new Error('no hint yet');
			return found;
		});

		expect(hint.querySelector('.heading')?.textContent).toBe(WORDS.checkNow);
		expect(hint.textContent).toContain(WORDS.checkNeedsSwitch('Recognize faces'));
	});

	it('takes one press at a time', async () => {
		mocks.pause.mockReturnValue(new Promise(() => {}));
		await draw();

		await press(WORDS.pause);
		await press(WORDS.checkNow);

		expect(mocks.check).not.toHaveBeenCalled();
	});

	it('is removed with what it brought once the switch is on, and the pane is told', async () => {
		await draw();
		await press(WORDS.remove);
		const dialog = document.querySelector<HTMLElement>('[role="alertdialog"]')!;
		expect(dialog.textContent).toContain(WORDS.removeConsequence(false));

		dialog.querySelector<HTMLButtonElement>('[role="switch"]')?.click();
		await settle();
		expect(dialog.textContent).toContain(WORDS.removeConsequence(true));
		await press(WORDS.removeBoth, dialog);

		expect(mocks.unsubscribe).toHaveBeenCalledExactlyOnceWith('sub-1', false);
		expect(mocks.decided).toHaveBeenCalledExactlyOnceWith(WORDS.removed('Night Shift'), 'd1', {
			after: onchanged
		});
		expect(onchanged).toHaveBeenCalledOnce();
	});
});

it('says the subscriptions could not be read, rather than that there are none', async () => {
	mocks.list.mockRejectedValue(new Error('down'));
	await draw();

	expect(host.textContent).toContain(WORDS.couldNotRead);
});
