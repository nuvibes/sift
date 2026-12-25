/* The column beside a cover: its opinions, and the one picker that puts a tag on it. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount, type ComponentProps } from 'svelte';

import { pressWithMouse } from '../../../test-setup';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, put: vi.fn(async () => ({})) }
}));

import EntityAbout from './EntityAbout.svelte';

type Props = ComponentProps<typeof EntityAbout>;

const TAGS = [
	{ id: 't1', name: 'dunes' },
	{ id: 't2', name: 'marram' },
	{ id: 't3', name: 'shore' }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.get.mockImplementation(async (path: string, asked?: { query: { prefix: string } }) => {
		if (path !== '/tags') return { state: {} };
		const items = TAGS.filter((one) => one.name.startsWith(asked?.query.prefix ?? ''));
		return { items, total: items.length };
	});
	mocks.post.mockImplementation(async (_path: string, { body }: { body: { name: string } }) => ({
		id: 't9',
		name: body.name,
		asset_count: 0
	}));
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(over: Partial<Props> = {}): Promise<void> {
	drawn = mount(EntityAbout, {
		target: host,
		props: {
			name: 'Bryn Calloway',
			counts: '3 files',
			oCount: null,
			favorite: false,
			rating: null,
			enrichedBy: [],
			madeBy: null,
			tags: [],
			editing: false,
			...over
		}
	});
	await settle();
}

const adder = () =>
	[...host.querySelectorAll<HTMLElement>('button')].find((one) =>
		one.textContent?.includes('Add tag')
	);
const choices = () => [...document.querySelectorAll<HTMLElement>('[data-choice-id]')];

/** Open the picker, and wait for the rows the server answered; one picked lately comes first. */
async function openPicker(ids: string[]): Promise<void> {
	pressWithMouse(adder()!);
	await vi.waitFor(() => {
		flushSync();
		expect(
			choices()
				.map((one) => one.dataset.choiceId)
				.sort()
		).toEqual(ids);
	});
}

it('offers the tags that are not on it yet, and hands over the one picked', async () => {
	const ontag = vi.fn();
	await draw({ tags: [TAGS[1]], ontag });
	await openPicker(['t1', 't3']);

	document.querySelector<HTMLElement>('[data-choice-id="t3"]')?.click();
	await settle();
	expect(ontag).toHaveBeenCalledOnce();
	expect(ontag.mock.calls[0][0]).toMatchObject({ id: 't3', name: 'shore' });
});

it('creates a tag under the name typed and puts it on', async () => {
	const ontag = vi.fn();
	await draw({ ontag });
	await openPicker(['t1', 't2', 't3']);

	const box = document.querySelector<HTMLInputElement>('[role="menu"] input')!;
	box.value = 'driftwood';
	box.dispatchEvent(new Event('input', { bubbles: true }));
	const create = await vi.waitFor(() => {
		flushSync();
		expect(choices()).toHaveLength(0);
		const found = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
			one.textContent?.includes('Create driftwood')
		);
		expect(found).toBeDefined();
		return found!;
	});
	create.click();

	await vi.waitFor(() => expect(ontag).toHaveBeenCalledOnce());
	expect(mocks.post).toHaveBeenCalledExactlyOnceWith('/tags', { body: { name: 'driftwood' } });
	expect(ontag.mock.calls[0][0]).toEqual({ id: 't9', name: 'driftwood' });
});

it('leaves its tags to the form while the form is up', async () => {
	await draw({ tags: [TAGS[0]], ontag: vi.fn(), onuntag: vi.fn(), editing: true });
	expect(host.querySelector('.tags')?.textContent).toContain('dunes');
	expect(adder()).toBeUndefined();
	expect(host.querySelectorAll('.tags button')).toHaveLength(0);
});

it('counts no tag already on it among the ones still to be found', async () => {
	await draw({ tags: [TAGS[1]], ontag: vi.fn() });
	await openPicker(['t1', 't3']);
	expect(document.body.textContent).not.toContain('keep typing to filter');
});
