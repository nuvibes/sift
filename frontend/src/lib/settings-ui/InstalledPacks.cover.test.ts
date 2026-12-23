import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const wire = vi.hoisted(() => ({ installedPacks: vi.fn(), removePack: vi.fn() }));
const decided = vi.hoisted(() => vi.fn());
vi.mock('$lib/people/fingerprint-packs', () => wire);
vi.mock('$lib/organize/organize.svelte', () => ({ decided }));

import { words } from '$lib/design/testing.svelte';
import { COPY } from './Faces.search';
import InstalledPacks from './InstalledPacks.svelte';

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

const FILE = {
	id: 'k1',
	name: 'harbor faces',
	version: '1',
	installed_at: 0,
	waiting: 0,
	faces: 4
};

beforeEach(() => {
	decided.mockReset();
	wire.removePack.mockReset().mockResolvedValue({ decision_id: 'd1' });
	wire.installedPacks.mockReset().mockResolvedValue([FILE]);
});

const listed = () => [...document.querySelectorAll('.file .name')].map(words);

const removes = () =>
	[...document.querySelectorAll('button')].filter((one) => words(one) === COPY.installed.remove);

async function draw(): Promise<ReturnType<typeof vi.fn<() => void>>> {
	const onchanged = vi.fn<() => void>();
	drawn = mount(InstalledPacks, {
		target: document.body,
		props: { read: 0, onchanged }
	}) as Record<string, unknown>;
	await until(() => listed().length > 0);
	return onchanged;
}

it('lists a removed file again once its removal is undone, and tells the pane', async () => {
	const onchanged = await draw();
	removes()[0].click();
	flushSync();
	wire.installedPacks.mockResolvedValue([]);
	(await until(() => document.querySelector('[role="alertdialog"], [role="dialog"]')))
		.querySelectorAll<HTMLButtonElement>('button')
		.forEach((one) => words(one) === COPY.installed.remove && one.click());
	await vi.waitFor(() => expect(onchanged).toHaveBeenCalledOnce());
	flushSync();
	expect(listed()).toEqual([]);
	expect(decided).toHaveBeenCalledExactlyOnceWith(
		COPY.installed.removed('harbor faces'),
		'd1',
		expect.anything()
	);

	wire.installedPacks.mockResolvedValue([FILE]);
	await decided.mock.calls[0][2].after();
	flushSync();

	expect(listed()).toEqual(['harbor faces']);
	expect(onchanged).toHaveBeenCalledTimes(2);
});
