import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const wire = vi.hoisted(() => ({ readServerFirewall: vi.fn(), openServerFirewall: vi.fn() }));
vi.mock('$lib/desktop/server-shell', () => wire);

import { COPY } from './General.search';
import ServerFirewall from './ServerFirewall.svelte';

const WORDS = COPY.server.firewall;

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

const until = <T>(find: () => T | null | undefined | false): Promise<T> =>
	vi.waitFor(() => {
		flushSync();
		const found = find();
		if (!found) throw new Error('not shown yet');
		return found;
	});

beforeEach(() => {
	wire.readServerFirewall.mockReset().mockResolvedValue({ state: 'closed' });
	wire.openServerFirewall.mockReset();
	drawn = mount(ServerFirewall, {
		target: document.body,
		props: { machine: 'harbor-pc', port: 8080 }
	}) as Record<string, unknown>;
});

const says = (sentence: string) => until(() => document.body.textContent?.includes(sentence));
const press = () => document.querySelector('button')!;

it('says nothing changed when the asking failed or was not approved, and may be asked again', async () => {
	await says(WORDS.action);
	wire.openServerFirewall.mockRejectedValueOnce(new Error('no answer'));
	press().click();
	await says(WORDS.waiting('harbor-pc'));
	await says(WORDS.unchanged);

	wire.openServerFirewall.mockResolvedValueOnce({ state: 'closed' });
	press().click();
	flushSync();
	expect(document.body.textContent).not.toContain(WORDS.unchanged);
	await says(WORDS.unchanged);

	wire.openServerFirewall.mockResolvedValueOnce({ state: 'open' });
	press().click();
	await says(WORDS.open(8080));
	expect(document.querySelector('button')).toBeNull();
	expect(wire.openServerFirewall).toHaveBeenLastCalledWith('private');
});
