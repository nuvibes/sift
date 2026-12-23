import { afterEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { words } from '$lib/design/testing.svelte';
import { session } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { GREYED } from '$lib/tips/greyed';
import { COPY as PANE } from './Sites.search';
import Tunnels from './Tunnels.svelte';
import { Tunnels as State, type Tunnel } from './tunnels-state.svelte';

const COPY = PANE.tunnels;

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

/** What resting on a control says of it, its heading first. */
async function said(control: Element): Promise<string> {
	control.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
	return vi.waitFor(() => {
		flushSync();
		const found = document.querySelector('[role="tooltip"]');
		if (!found) throw new Error('nothing said yet');
		return words(found);
	});
}

/** A reader already holding its answers, which asks the server for nothing by itself. */
function draw(items: Partial<Tunnel>[]): State {
	const tunnels = new State();
	tunnels.items = items.map((one, at) => ({
		id: `t${at}`,
		name: `harbor ${at}`,
		enabled: false,
		running: false,
		up: false,
		draining: false,
		last_handshake_at: null,
		problem: null,
		endpoint: null,
		can_host: null,
		...one
	})) as Tunnel[];
	tunnels.loaded = true;
	tunnels.load = async () => {};
	tunnels.watch = () => () => {};
	drawn = mount(Tunnels, { target: document.body, props: { tunnels } }) as Record<string, unknown>;
	flushSync();
	return tunnels;
}

it('says a tunnel finishing its downloads once switched off, apart from one connected', () => {
	vi.spyOn(session, 'secretsLocked', 'get').mockReturnValue(false);
	draw([{ draining: true }, { enabled: true, up: true }]);

	const badges = [...document.querySelectorAll('.badge')];
	expect(badges).toHaveLength(2);
	expect(words(badges[0])).toContain(COPY.states.finishing);
	expect(words(badges[1])).toContain(COPY.states.connected);
	expect(badges[0].className).not.toBe(badges[1].className);
});

it('sends a configuration pasted into the box with its name, and empties both', async () => {
	vi.spyOn(session, 'secretsLocked', 'get').mockReturnValue(false);
	const show = vi.spyOn(toasts, 'show').mockReturnValue(1);
	const post = vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
	draw([]);
	const name = document.querySelector<HTMLInputElement>('form input:not([type="file"])')!;
	const paste = document.querySelector<HTMLTextAreaElement>('form textarea')!;
	for (const [box, text] of [
		[name, 'harbor'],
		[paste, '[Interface]']
	] as const) {
		box.value = text;
		box.dispatchEvent(new Event('input', { bubbles: true }));
	}
	flushSync();

	document.querySelector<HTMLButtonElement>('form button[type="submit"]')!.click();

	await vi.waitFor(() =>
		expect(show).toHaveBeenCalledExactlyOnceWith(COPY.imported, { tone: 'success' })
	);
	expect(JSON.stringify(post.mock.calls)).toContain('[Interface]');
	flushSync();
	expect(name.value).toBe('');
	expect(paste.value).toBe('');
});

it('says under its own name why a locked tunnel cannot be switched', async () => {
	vi.spyOn(session, 'secretsLocked', 'get').mockReturnValue(true);
	draw([{ enabled: true }]);
	const press = document.querySelector<HTMLButtonElement>('[role="switch"]')!;
	expect(press.disabled).toBe(true);

	const why = await said(press);
	expect(why).toContain('harbor 0');
	expect(why).toContain(GREYED.secretsLocked);
});

it('says why nothing can be imported while a box is empty', async () => {
	vi.spyOn(session, 'secretsLocked', 'get').mockReturnValue(false);
	draw([]);
	const press = document.querySelector<HTMLButtonElement>('form button[type="submit"]')!;
	expect(press.disabled).toBe(true);

	const why = await said(press);
	expect(why).toContain(COPY.importButton);
	expect(why).toContain(GREYED.emptyBoxes);
});
