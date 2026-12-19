/* The sharing switch and the firewall of the computer running Sift, seen from another computer.
 * Both are drawn under Reaching Sift on Privacy and Security, and every press asks the SERVER. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import ServerFirewall from './ServerFirewall.svelte';
import ServerSharing from './ServerSharing.svelte';
import { COPY } from './General.search';
import { NETWORK_SHARING } from './NetworkSharing.search';

const readServerFirewall = vi.hoisted(() => vi.fn());
const openServerFirewall = vi.hoisted(() => vi.fn());
const setServerSharing = vi.hoisted(() => vi.fn());
const followSwitch = vi.hoisted(() => vi.fn());

vi.mock('$lib/desktop/server-shell', () => ({
	readServerFirewall,
	openServerFirewall,
	setServerSharing
}));

vi.mock('$lib/shell/health', () => ({ serverBootId: async () => 'run-1' }));
vi.mock('./follow-switch', () => ({ followSwitch }));

const SHARED_ON_NETWORK = {
	enabled: true,
	live: true,
	address: 'http://192.168.1.20:5171',
	port: 5171
};

let host: HTMLDivElement;
let shown: Record<string, unknown> | null = null;

beforeEach(() => {
	readServerFirewall.mockResolvedValue({ state: 'closed', networks: ['Private'], scope: null });
	openServerFirewall.mockResolvedValue({ state: 'open', networks: ['Private'], scope: 'private' });
	setServerSharing.mockResolvedValue({ ok: true, refusal: null });
	followSwitch.mockResolvedValue(false);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (shown) unmount(shown);
	shown = null;
	host.remove();
	vi.clearAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function drawSharing() {
	shown = mount(ServerSharing, {
		target: host,
		props: { machine: 'DESK-ONE', sharing: SHARED_ON_NETWORK, arrive: () => {} }
	});
	await settle();
}

function sharingSwitch(): HTMLElement {
	const found = [...host.querySelectorAll('[role="switch"]')].find(
		(one) => one.getAttribute('aria-label') === NETWORK_SHARING.name
	);
	if (!found) throw new Error('no sharing switch');
	return found as HTMLElement;
}

function pressInPage(words: string) {
	const press = [...document.body.querySelectorAll('button')].find(
		(one) => one.textContent?.trim() === words
	);
	if (!press) throw new Error(`no button saying ${words}`);
	press.click();
}

it('opens the firewall there, and says it is approved at that computer', async () => {
	shown = mount(ServerFirewall, { target: host, props: { machine: 'DESK-ONE', port: 5171 } });
	await settle();

	expect(host.textContent).toContain(COPY.server.firewall.closed);
	expect(host.textContent).toContain(COPY.server.firewall.approveThere);
	const press = [...host.querySelectorAll('button')].find((one) =>
		one.textContent?.includes(COPY.server.firewall.action)
	);
	press?.click();
	await settle();

	expect(openServerFirewall).toHaveBeenCalledWith('private');
	expect(host.textContent).toContain(COPY.server.firewall.open(5171));
});

it('asks before turning sharing off there, and says this window is cut off afterwards', async () => {
	await drawSharing();

	expect(sharingSwitch().getAttribute('aria-checked')).toBe('true');
	sharingSwitch().click();
	await settle();

	expect(document.body.textContent).toContain(COPY.server.sharing.offSays('DESK-ONE'));
	expect(setServerSharing).not.toHaveBeenCalled();

	pressInPage(COPY.server.sharing.offConfirm);
	await settle();

	expect(setServerSharing).toHaveBeenCalledWith(false);
	expect(host.textContent).toContain(COPY.server.sharing.cutOff('DESK-ONE'));
	expect(followSwitch).toHaveBeenCalledOnce();
});

it('says the refusal of the app there in its words, and puts the switch back', async () => {
	setServerSharing.mockResolvedValue({ ok: false, refusal: 'Not running its own library.' });
	await drawSharing();

	sharingSwitch().click();
	await settle();
	pressInPage(COPY.server.sharing.offConfirm);
	await settle();

	expect(host.textContent).toContain('Not running its own library.');
	expect(sharingSwitch().getAttribute('aria-checked')).toBe('true');
	expect(followSwitch).not.toHaveBeenCalled();
});

it('puts the sharing switch back on when the question is closed without stopping', async () => {
	await drawSharing();

	sharingSwitch().click();
	await settle();
	pressInPage('Cancel');
	await settle();

	expect(setServerSharing).not.toHaveBeenCalled();
	expect(sharingSwitch().getAttribute('aria-checked')).toBe('true');
});
