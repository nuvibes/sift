import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Tunnels from './Tunnels.svelte';
import { Tunnels as TunnelsState, type Tunnel } from './tunnels-state.svelte';
import { COPY } from './Sites.search';
import { toasts } from '$lib/shell/toasts.svelte';

/* The address beside a tunnel in Settings is the SERVER it connects to, and it says so: the same
 * words the Downloads table and a download's details put on the same number. */

let host: HTMLElement;
let showing: Record<string, unknown> | null = null;

function tunnel(over: Partial<Tunnel> = {}): Tunnel {
	return {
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
	};
}

/** A reader already carrying its answers, which never asks the server. */
function reader(items: Tunnel[]): TunnelsState {
	const tunnels = new TunnelsState();
	tunnels.items = items;
	tunnels.loaded = true;
	tunnels.load = async () => {};
	tunnels.watch = () => () => {};
	return tunnels;
}

function show(items: Tunnel[]) {
	host = document.createElement('div');
	document.body.append(host);
	showing = mount(Tunnels, { target: host, props: { tunnels: reader(items) } });
	flushSync();
}

const words = (node: Element | null) => (node?.textContent ?? '').replace(/\s+/g, ' ').trim();

afterEach(() => {
	if (showing) unmount(showing);
	showing = null;
	host?.remove();
	document.body.innerHTML = '';
});

describe("a tunnel's address in Settings", () => {
	it('is labelled as the tunnel server, and its control names it that way', () => {
		show([tunnel()]);

		const server = host.querySelector('.server');
		expect(words(server)).toMatch(/^Tunnel server 198\./);
		expect(server?.querySelector('button')?.getAttribute('aria-label')).toBe(
			'Show the whole of the address of the VPN server Sweden is connected to'
		);
	});

	it('is not drawn, label and all, for a tunnel that is not connected', () => {
		show([tunnel({ up: false, running: false })]);

		expect(host.querySelector('.server')).toBeNull();
		expect(words(host)).not.toContain('Tunnel server');
	});
});

/* Whether a tunnel can host a swap is the server's answer from the last try (`can_host`), and
 * each row says it in one of three ways. */
describe('whether a tunnel can host a swap', () => {
	it('says each of the three answers on its own row', () => {
		show([
			tunnel({ id: 't1', name: 'Sweden', can_host: true }),
			tunnel({ id: 't2', name: 'Norway', can_host: false }),
			tunnel({ id: 't3', name: 'Finland', can_host: null })
		]);

		const said = [...host.querySelectorAll('.hosting')].map((node) => words(node));
		expect(said).toEqual([
			'Can start a Swap',
			"This tunnel can't start a Swap. You need a tunnel to a P2P VPN server with port forwarding turned on.",
			'Not tried for a Swap yet'
		]);
	});

	it('is said while the tunnel is off, because it was measured and stays true', () => {
		show([tunnel({ enabled: false, running: false, up: false, can_host: false })]);

		expect(words(host.querySelector('.hosting'))).toBe(
			"This tunnel can't start a Swap. You need a tunnel to a P2P VPN server with port forwarding turned on."
		);
	});

	it('explains under the list which tunnel can host, and that downloads pause', () => {
		show([tunnel()]);

		// The sentence, without the note's glyph (whose ligature is text too).
		const note = [...host.querySelectorAll('.note span')].find((node) =>
			words(node).startsWith('To start a Swap, you need a tunnel')
		);
		expect(words(note ?? null)).toBe(
			'To start a Swap, you need a tunnel to a P2P VPN server with port forwarding turned on. Downloads through that tunnel pause for a moment when a Swap starts or ends.'
		);
		// Under the list, not above it: the list comes first in the page's order.
		const list = host.querySelector('.hosting');
		expect(
			list && note && list.compareDocumentPosition(note) & Node.DOCUMENT_POSITION_FOLLOWING
		).toBeTruthy();
	});

	it('explains it before any tunnel is imported, when it decides which one to import', () => {
		show([]);

		expect(words(host)).toContain(
			'To start a Swap, you need a tunnel to a P2P VPN server with port forwarding turned on'
		);
	});
});

describe("a tunnel's state pill", () => {
	it('is not drawn beside an off switch, which already says Off', () => {
		show([tunnel({ enabled: false, running: false, up: false })]);
		const row = host.querySelector('.name')?.closest('li');
		expect(words(row ?? null)).toContain('Sweden');
		expect(row?.querySelector('.badge'), 'an Off pill came back').toBeNull();
	});

	it('is drawn for a state the switch cannot say', () => {
		show([tunnel({ up: false, running: false })]);
		const row = host.querySelector('.name')?.closest('li');
		expect(words(row?.querySelector('.badge') ?? null)).toContain(
			COPY.tunnels.states.notConnecting
		);
	});
});

describe("replacing a tunnel's configuration", () => {
	function choose(state: TunnelsState, contents: string) {
		host = document.createElement('div');
		document.body.append(host);
		showing = mount(Tunnels, { target: host, props: { tunnels: state } });
		flushSync();
		const input = host.querySelector<HTMLInputElement>(
			`input[aria-label="${COPY.tunnels.replaceFor('Sweden')}"]`
		);
		expect(input).not.toBeNull();
		Object.defineProperty(input, 'files', { value: [new File([contents], 'sweden.conf')] });
		input!.dispatchEvent(new Event('change', { bubbles: true }));
	}

	afterEach(() => toasts.clear());

	it('says it was replaced', async () => {
		const state = reader([tunnel()]);
		let sent: string | null = null;
		state.replaceConfig = async (_one, config) => {
			sent = config;
			return undefined;
		};
		choose(state, '[Interface]\nPrivateKey = x');
		await vi.waitFor(() =>
			expect(toasts.items.map((one) => one.message)).toContain('Configuration replaced for Sweden')
		);
		expect(sent).toContain('[Interface]');
		expect(toasts.items[0]?.tone).toBe('success');
	});

	it("says the server's reason when it is refused", async () => {
		const state = reader([tunnel()]);
		state.replaceConfig = async () => 'The file is missing its [Peer] section.';
		choose(state, 'nonsense');
		await vi.waitFor(() => expect(toasts.items[0]?.tone).toBe('error'));
		expect(toasts.items[0]?.message).toContain('[Peer]');
	});

	it('refuses an empty file with a sentence, and sends nothing', async () => {
		const state = reader([tunnel()]);
		let asked = false;
		state.replaceConfig = async () => {
			asked = true;
			return undefined;
		};
		choose(state, '  \n');
		await vi.waitFor(() => expect(toasts.items[0]?.tone).toBe('error'));
		expect(toasts.items[0]?.message).toContain('That file is empty');
		expect(asked).toBe(false);
	});
});

describe('the Import a tunnel form', () => {
	const button = () =>
		[...host.querySelectorAll<HTMLButtonElement>('button[type="submit"]')].find((one) =>
			words(one).endsWith(COPY.tunnels.importButton)
		);

	it('cannot be sent until it has a name and a configuration', () => {
		show([]);
		expect(button()?.disabled).toBe(true);
		const [name] = [...host.querySelectorAll<HTMLInputElement>('input:not([type="file"])')];
		const config = host.querySelector<HTMLTextAreaElement>('textarea');
		name.value = 'Sweden';
		name.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		expect(button()?.disabled, 'sendable with no configuration').toBe(true);
		config!.value = '[Interface]';
		config!.dispatchEvent(new Event('input', { bubbles: true }));
		flushSync();
		expect(button()?.disabled).toBe(false);
	});
});

describe('Import a tunnel at rest', () => {
	it('is folded under its name once there is a tunnel, and open while there is none', () => {
		show([tunnel()]);
		const fold = [...host.querySelectorAll('details')].find(
			(one) => words(one.querySelector(':scope > summary')) === COPY.tunnels.import
		);
		expect(fold, 'the form is folded under its name').toBeTruthy();
		expect(fold?.hasAttribute('open')).toBe(false);
		expect(fold?.querySelector('textarea')).not.toBeNull();
		unmount(showing as Record<string, unknown>);
		showing = null;
		host.remove();

		show([]);
		const summaries = [...host.querySelectorAll('summary')].map((one) => words(one));
		expect(summaries).not.toContain(COPY.tunnels.import);
		expect(host.querySelector('textarea')).not.toBeNull();
	});
});
