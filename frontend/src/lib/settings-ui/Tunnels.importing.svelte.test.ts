// SPDX-License-Identifier: AGPL-3.0-or-later
/* Importing a tunnel from a file or a paste, switching one, deleting one, and what a locked Sift
 * says of them all. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const show = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show } }));

import { words } from '$lib/design/testing.svelte';
import { session } from '$lib/shell/session.svelte';
import { COPY as PANE } from './Sites.search';
import Tunnels from './Tunnels.svelte';
import { Tunnels as TunnelsState, type Tunnel } from './tunnels-state.svelte';

const COPY = PANE.tunnels;

const tunnel = (over: Partial<Tunnel> = {}): Tunnel => ({
	id: 't1',
	name: 'Sweden',
	enabled: true,
	running: true,
	up: true,
	draining: false,
	last_handshake_at: 1,
	problem: null,
	endpoint: '198.51.100.7',
	can_host: null,
	...over
});

let host: HTMLElement;
let drawn: Record<string, unknown> | undefined;
let locked = false;

function draw(items: Tunnel[] = []) {
	const state = new TunnelsState();
	state.items = items;
	state.loaded = true;
	state.load = async () => {};
	state.watch = () => () => {};
	const asked = {
		add: vi.spyOn(state, 'add').mockResolvedValue(undefined),
		start: vi.spyOn(state, 'start').mockResolvedValue(undefined),
		stop: vi.spyOn(state, 'stop').mockResolvedValue(undefined),
		remove: vi.spyOn(state, 'remove').mockResolvedValue(undefined)
	};
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(Tunnels, { target: host, props: { tunnels: state } });
	flushSync();
	return asked;
}

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

const nameBox = () =>
	host.querySelector<HTMLInputElement>('form input[type="text"], form input:not([type])')!;
const configBox = () => host.querySelector<HTMLTextAreaElement>('form textarea')!;
const submit = () => host.querySelector<HTMLButtonElement>('button[type="submit"]')!;

function type(box: HTMLInputElement | HTMLTextAreaElement, text: string): void {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function drop(kind: string, file?: File): Event {
	const event = new Event(kind, { bubbles: true, cancelable: true });
	Object.assign(event, { dataTransfer: { files: file ? [file] : [], types: ['Files'] } });
	host.querySelector('[data-drop-zone]')!.dispatchEvent(event);
	flushSync();
	return event;
}

beforeEach(() => {
	show.mockReset();
	locked = false;
	vi.spyOn(session, 'secretsLocked', 'get').mockImplementation(() => locked);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

describe('importing', () => {
	it('reads a dropped file, and names the tunnel after it', async () => {
		const asked = draw();
		expect(drop('dragover').defaultPrevented).toBe(true);
		drop('dragleave');
		drop('drop', new File(['[Interface]'], 'harbor.conf'));
		await vi.waitFor(() => expect(configBox().value).toBe('[Interface]'));
		flushSync();
		expect(nameBox().value).toBe('harbor');

		submit().click();
		await settle();
		expect(asked.add).toHaveBeenCalledWith('harbor', '[Interface]');
		expect(show).toHaveBeenCalledWith(COPY.imported, { tone: 'success' });
		expect(nameBox().value).toBe('');
		expect(configBox().value).toBe('');
	});

	it('keeps a name already typed, and does nothing for a drop with no file', async () => {
		draw();
		type(nameBox(), 'Norway');
		drop('drop');
		await settle();
		expect(configBox().value).toBe('');
		drop('drop', new File(['[Interface]'], 'harbor.conf'));
		await vi.waitFor(() => expect(configBox().value).toBe('[Interface]'));
		expect(nameBox().value).toBe('Norway');
	});

	it('keeps what was typed, with the reason, when it is refused', async () => {
		const asked = draw();
		asked.add.mockResolvedValue('The file is missing its [Peer] section.');
		type(nameBox(), 'Norway');
		type(configBox(), 'nonsense');
		submit().click();
		await settle();
		expect(words(host)).toContain('The file is missing its [Peer] section.');
		expect(configBox().value).toBe('nonsense');
		expect(show).not.toHaveBeenCalled();
	});
});

describe('a tunnel', () => {
	const press = () => host.querySelector<HTMLElement>('[role="switch"]')!.click();

	it('is stopped and started by its switch, and a refusal is said', async () => {
		const asked = draw([tunnel()]);
		press();
		await settle();
		expect(asked.stop).toHaveBeenCalledWith(expect.objectContaining({ id: 't1' }));
		void unmount(drawn!);
		document.body.innerHTML = '';

		const again = draw([tunnel({ enabled: false, up: false })]);
		again.start.mockResolvedValue('Port 51820 is in use');
		press();
		await settle();
		expect(again.start).toHaveBeenCalledTimes(1);
		expect(show).toHaveBeenCalledWith('Port 51820 is in use', { tone: 'error' });
	});

	it('is deleted only after the question', async () => {
		const asked = draw([tunnel()]);
		host.querySelector<HTMLElement>(`button[aria-label="${COPY.deleteNamed('Sweden')}"]`)!.click();
		await settle();
		expect(words(document.body)).toContain(COPY.deleteTitle('Sweden'));
		expect(asked.remove).not.toHaveBeenCalled();
		[
			...document.querySelectorAll<HTMLElement>(
				'[role="alertdialog"] button, [role="dialog"] button'
			)
		]
			.find((one) => words(one) === COPY.deleteConfirm)!
			.click();
		await settle();
		expect(asked.remove).toHaveBeenCalledWith(expect.objectContaining({ id: 't1' }));
	});

	it('says what it is doing, and why the last start failed', () => {
		draw([
			tunnel({ draining: true }),
			tunnel({ id: 't2', name: 'Norway', up: false, problem: 'Port 51820 is in use' })
		]);
		const badges = [...host.querySelectorAll('.badge')].map(words);
		expect(badges).toEqual([COPY.states.finishing, COPY.states.notConnecting]);
		expect(words(host)).toContain('Port 51820 is in use');
	});
});

describe('while Sift is locked', () => {
	it('says so on every tunnel, and takes neither a switch nor an import', () => {
		locked = true;
		draw([tunnel()]);
		expect(words(host.querySelector('.badge'))).toBe(COPY.states.locked);
		const toggle = host.querySelector<HTMLButtonElement>('[role="switch"]')!;
		expect(toggle.disabled).toBe(true);
		expect(toggle.getAttribute('aria-checked')).toBe('false');
		void unmount(drawn!);
		document.body.innerHTML = '';

		draw();
		type(nameBox(), 'Norway');
		type(configBox(), '[Interface]');
		expect(submit().disabled).toBe(true);
		expect(words(host)).toContain(COPY.lockedFirst);
	});
});
