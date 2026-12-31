/*
 * What a username's sheet says when a write is refused, and joining the username to a person from
 * the picker in it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', async (importActual) => ({
	...(await importActual<typeof import('$lib/api/client')>()),
	api: {
		get: vi.fn(async () => ({})),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({})),
		del: vi.fn(async () => ({}))
	}
}));
const writes = vi.hoisted(() => ({ save: vi.fn(), attach: vi.fn(), detach: vi.fn() }));
vi.mock('$lib/people/usernames.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/people/usernames.svelte')>()),
	usernames: writes
}));
vi.mock('$lib/people/people-picker', () => ({
	askPeople: vi.fn(async (typed: string) => ({
		choices: [{ id: 'p-2', name: 'Orla Tennant' }].filter((one) => one.name.includes(typed)),
		more: 0
	})),
	// The picker's own: the name typed, picked as it stands (`typed-person`).
	makePerson: async (name: string) => typedPerson(name)
}));
vi.mock('$lib/entity/creator-art.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/entity/creator-art.svelte')>()),
	usernameArt: (one: { username: string }) => `/api/creator-art/${one.username}`
}));

import UsernameLines from './UsernameLines.svelte';
import { ApiError } from '$lib/api/client';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { words } from '$lib/design/testing.svelte';
import { typedPerson } from '$lib/people/typed-person';
import type { Username } from '$lib/people/usernames.svelte';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

function username(over: Partial<Username> = {}): Username {
	return {
		id: 'u-1',
		username: 'orlatennant',
		display_name: null,
		asset_count: 3,
		size_bytes: null,
		site_id: 's-1',
		site_name: 'Northlight Media',
		site_icon: null,
		person_id: null,
		person_name: null,
		number: null,
		number_said: null,
		number_via: null,
		url: null,
		name_candidates: 0,
		...over
	};
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
const onchanged = vi.fn();

beforeEach(() => {
	onchanged.mockClear();
	for (const one of Object.values(writes)) one.mockReset();
	session.viewer = { role: 'admin' } as Viewer;
	vi.spyOn(toasts, 'show').mockReturnValue(0);
	host = document.body.appendChild(document.createElement('div'));
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	session.viewer = undefined;
	vi.restoreAllMocks();
});

async function eventually(check: () => void) {
	await vi.waitFor(() => {
		flushSync();
		check();
	});
}

const sheet = () => document.querySelector('[role="dialog"]');
const said = () => vi.mocked(toasts.show).mock.calls.map(([one]) => wordsOf(one));
const button = (label: string, within: ParentNode = document) =>
	[...within.querySelectorAll('button')].find((one) => words(one) === label)!;

/** Draw one username and open its sheet. */
async function open(over: Partial<Username> = {}) {
	mounted = mount(UsernameLines, {
		target: host,
		props: { usernames: [username(over)], onchanged }
	});
	flushSync();
	button('orlatennant', host).click();
	await eventually(() => expect(words(sheet())).toContain('orlatennant on Northlight Media'));
}

function type(label: string, value: string) {
	const box = [...document.querySelectorAll<HTMLInputElement>('[role="dialog"] input')].find(
		(one) => words(one.labels?.[0]) === label
	)!;
	box.value = value;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

/** Open the people picker and give back the row holding these words, once it is there. */
async function personRow(holding: string, typed = '') {
	button('Choose a Person').dispatchEvent(
		new PointerEvent('pointerdown', { bubbles: true, button: 0 })
	);
	await eventually(() => expect(document.querySelector('[role="menu"]')).not.toBeNull());
	if (typed) {
		await eventually(() => expect(document.querySelector('[role="menu"] input')).not.toBeNull());
		const box = document.querySelector<HTMLInputElement>('[role="menu"] input')!;
		box.value = typed;
		box.dispatchEvent(new Event('input', { bubbles: true }));
	}
	const found = () =>
		[...document.querySelectorAll<HTMLElement>('[role="menu"] .item')].find((one) =>
			words(one).includes(holding)
		);
	await eventually(() =>
		expect(found(), words(document.querySelector('[role="menu"]'))).toBeDefined()
	);
	return found()!;
}

describe('the ID', () => {
	it('takes digits only, and sends nothing else', async () => {
		await open();
		type('Northlight Media ID', '12ab');
		button('Save ID').click();
		flushSync();

		expect(words(sheet())).toContain('An ID can only contain numbers.');
		expect(writes.save).not.toHaveBeenCalled();
	});
});

describe('the page link and display name', () => {
	it.each([
		[422, 'A link needs to start with http:// or https://.'],
		[500, "Sift couldn't save the username details."]
	])('says why when the server answers %i', async (status, sentence) => {
		writes.save.mockRejectedValue(new ApiError(status, 'no'));
		await open();
		type('Page link', 'ftp://example.com/orla');
		button('Save').click();

		await eventually(() => expect(words(sheet())).toContain(sentence));
		expect(onchanged).not.toHaveBeenCalled();
	});
});

describe('who it belongs to', () => {
	it('joins the person picked, says so with both names, and tells the page', async () => {
		writes.attach.mockResolvedValue({ person_id: 'p-2', person_name: 'Orla Tennant' });
		await open();
		expect(words(sheet())).toContain("Doesn't belong to anyone yet");
		(await personRow('Orla Tennant')).click();

		await eventually(() => expect(words(sheet())).toContain('Belongs to Orla Tennant'));
		expect(writes.attach).toHaveBeenCalledWith('u-1', { personId: 'p-2' });
		expect(said()).toEqual(['orlatennant is Orla Tennant']);
		expect(onchanged).toHaveBeenCalledTimes(1);
	});

	it('joins somebody new by the name typed, in one call', async () => {
		writes.attach.mockResolvedValue({ person_id: null, person_name: null });
		await open();
		(await personRow('Create Elina Sorrel', 'Elina Sorrel')).click();

		await eventually(() => expect(said()).toEqual(['orlatennant is this Person']));
		// ONE call: the join carries the name and the server makes the person with it, so the
		// join's Undo takes back both.
		expect(writes.attach).toHaveBeenCalledTimes(1);
		expect(writes.attach).toHaveBeenCalledWith('u-1', { newPersonName: 'Elina Sorrel' });
	});

	it('belongs to nobody still when the join is refused', async () => {
		writes.attach.mockRejectedValue(new Error('down'));
		await open();
		(await personRow('Orla Tennant')).click();

		await eventually(() => expect(said()).toEqual(["Sift couldn't assign that username"]));
		expect(words(sheet())).toContain("Doesn't belong to anyone yet");
		expect(onchanged).not.toHaveBeenCalled();
	});

	it("says the server's own sentence where a join or a removal is refused with one", async () => {
		const why = 'That username was merged while this page was open.';
		const refused = new ApiError(409, why, why, undefined, false, true);
		writes.attach.mockRejectedValue(refused);
		writes.detach.mockRejectedValue(refused);
		await open({ person_id: 'p-2', person_name: 'Orla Tennant' });
		button('Remove from Orla Tennant').click();
		await eventually(() => expect(said()).toEqual([why]));
	});

	it('stays with the person when it could not be taken off them', async () => {
		writes.detach.mockRejectedValue(new Error('down'));
		await open({ person_id: 'p-2', person_name: 'Orla Tennant' });
		button('Remove from Orla Tennant').click();

		await eventually(() =>
			expect(said()).toEqual(["Sift couldn't remove that username from the person"])
		);
		expect(words(sheet())).toContain('Belongs to Orla Tennant');
		expect(onchanged).not.toHaveBeenCalled();
	});
});

describe('the line', () => {
	it('drops a picture that will not load, keeping the username', async () => {
		await open();
		const mark = host.querySelector('img.mark')!;
		expect(mark.getAttribute('src')).toBe('/api/creator-art/orlatennant');
		mark.dispatchEvent(new Event('error'));
		flushSync();

		expect(host.querySelector('img.mark')).toBeNull();
		expect(button('orlatennant', host)).toBeDefined();
	});

	it('opens again after Escape shuts its sheet', async () => {
		await open();
		document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
		await eventually(() => expect(sheet()).toBeNull());

		button('orlatennant', host).click();
		await eventually(() => expect(sheet()).not.toBeNull());
	});
});
