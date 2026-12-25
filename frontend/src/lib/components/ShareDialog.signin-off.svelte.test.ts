/* A guest whose sign-in is turned off: the row reads as what is set for them, and one sentence
 * says why they see nothing. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import ShareDialog from './ShareDialog.svelte';
import { noServerAt } from '../../test-setup';
import { settingChanges } from '$lib/library/changes.svelte';
import type { Grant, GrantSource, ShareableUser, ShareTarget } from '$lib/library/sharing';

const mocks = vi.hoisted(() => ({
	fetchUsers: vi.fn(),
	fetchGrants: vi.fn(),
	fetchSources: vi.fn(),
	fetchGroups: vi.fn()
}));

vi.mock('$lib/library/sharing', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/sharing')>()),
	fetchUsers: mocks.fetchUsers,
	fetchGrants: mocks.fetchGrants,
	fetchSources: mocks.fetchSources,
	fetchVaultSources: async () => []
}));
vi.mock('$lib/library/guest-groups', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/library/guest-groups')>()),
	fetchGroups: mocks.fetchGroups,
	fetchGroupGrants: async () => []
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

/* The settings bell rings every reader of the settings. */
noServerAt('/api/settings');

const SAID =
	"This guest's sign-in is turned off, so they see nothing until you turn on sign-in in User Management.";

const OFF: ShareableUser = { id: 'u2', username: 'quillmoss', role: 'guest', disabled: true };
const ON: ShareableUser = { id: 'u3', username: 'sam', role: 'guest', disabled: false };
const FILE: ShareTarget = { type: 'item', id: 'a1', label: 'marram.mp4' };
const OTHER: ShareTarget = { type: 'item', id: 'a2', label: 'dune.mp4' };

function source(user: ShareableUser, more: Partial<GrantSource> = {}): GrantSource {
	return {
		subject_user_id: user.id,
		username: user.username,
		effect: 'share',
		source_type: 'person',
		source_id: 'p1',
		source_name: 'Bramble',
		here: false,
		decides: true,
		...more
	};
}

function made(user: ShareableUser, more: Partial<Grant> = {}): Grant {
	return {
		subject_user_id: user.id,
		username: user.username,
		effect: 'share',
		created_at: 0,
		direct: true,
		through: [],
		...more
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settled() {
	for (let turn = 0; turn < 4; turn += 1) {
		flushSync();
		await tick();
	}
}

async function open(
	sources: GrantSource[],
	{ grants = [] as Grant[], targets = [FILE], groups = [] as unknown[] } = {}
) {
	mocks.fetchUsers.mockResolvedValue([OFF, ON]);
	mocks.fetchGrants.mockResolvedValue(grants);
	mocks.fetchSources.mockResolvedValue(sources);
	mocks.fetchGroups.mockResolvedValue(groups);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(ShareDialog, { target: host, props: { open: true, targets } });
	await settled();
}

function row(name: string): HTMLElement {
	const found = [...document.querySelectorAll<HTMLElement>('.share-sheet .row')].find(
		(one) => one.querySelector('.name')?.textContent === name
	);
	if (!found) throw new Error(`no row for ${name}`);
	return found;
}

function words(element: Element | null | undefined): string | null {
	return element ? (element.textContent ?? '').replace(/\s+/g, ' ').trim() : null;
}

/** Everything a row draws of what is set: the word, its colour, each reason, each button. */
function drawnFor(name: string) {
	const one = row(name);
	return {
		word: words(one.querySelector('.standing')),
		colour: one.querySelector<HTMLElement>('.standing')?.dataset.standing,
		reasons: [...one.querySelectorAll('.reason')].map((each) => [
			words(each),
			each.classList.contains('beaten')
		]),
		buttons: [...one.querySelectorAll('.choices button')].map((each) => [
			each.getAttribute('aria-pressed'),
			each.classList.contains('reached'),
			each.classList.contains('beaten')
		])
	};
}

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host?.remove();
	document.querySelectorAll('.share-sheet').forEach((one) => one.remove());
	vi.clearAllMocks();
});

describe("a guest's sign-in turned off", () => {
	it('draws a share from elsewhere as Shared, in its colour, and says they see nothing', async () => {
		await open([source(OFF), source(ON)]);
		expect(drawnFor('quillmoss')).toEqual({
			word: 'Shared',
			colour: 'shared',
			reasons: [['by the person Bramble', false]],
			buttons: [
				['false', true, false],
				['false', false, false]
			]
		});
		expect(drawnFor('sam')).toEqual(drawnFor('quillmoss'));
		expect(words(row('quillmoss').querySelector('.signin-off'))).toBe(SAID);
		expect(row('quillmoss').querySelector('.signin-off a')?.getAttribute('href')).toBe(
			'/settings/users'
		);
		expect(row('sam').querySelector('.signin-off')).toBeNull();
	});

	it('draws a restriction as Restricted, in its colour', async () => {
		await open([source(OFF, { effect: 'restrict', source_type: 'folder', source_name: 'Dunes' })]);
		expect(drawnFor('quillmoss')).toMatchObject({
			word: 'Restricted',
			colour: 'restricted',
			reasons: [['by the folder Dunes', false]]
		});
		expect(words(row('quillmoss').querySelector('.signin-off'))).toBe(SAID);
	});

	it('says it over a selection of several things', async () => {
		await open([], { grants: [made(OFF)], targets: [FILE, OTHER] });
		expect(drawnFor('quillmoss')).toMatchObject({ word: 'Shared', colour: 'shared' });
		expect(words(row('quillmoss').querySelector('.signin-off'))).toBe(SAID);
	});

	it('does not say they still see a thing a group gives them', async () => {
		const through = [{ group_id: 'g1', name: 'Friends' }];
		await open([source(OFF, { here: true, source_type: 'item', source_id: 'a1' })], {
			grants: [made(OFF, { through }), made(ON, { through })],
			groups: [{ id: 'g1', name: 'Friends', members: 2, things: 1, only: null }]
		});
		for (const name of ['quillmoss', 'sam']) {
			row(name).querySelector<HTMLButtonElement>('.choices button')?.click();
		}
		await settled();
		expect(words(row('quillmoss').querySelector('.still span'))).toMatch(
			/^This is still shared with quillmoss through the group Friends\. To stop that, /
		);
		expect(words(row('sam').querySelector('.still span'))).toMatch(
			/^sam still sees this through the group Friends\. To stop that, /
		);
	});

	it('follows a sign-in turned on while the panel is open, and keeps the list on a failure', async () => {
		await open([source(OFF)]);
		mocks.fetchUsers.mockRejectedValueOnce(new Error('no'));
		settingChanges.changed();
		await settled();
		expect(words(row('quillmoss').querySelector('.signin-off'))).toBe(SAID);
		mocks.fetchUsers.mockResolvedValue([{ ...OFF, disabled: false }, ON]);
		settingChanges.changed();
		await settled();
		expect(row('quillmoss').querySelector('.signin-off')).toBeNull();
		expect(drawnFor('quillmoss')).toMatchObject({ word: 'Shared', colour: 'shared' });
	});
});
