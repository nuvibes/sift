// SPDX-License-Identifier: AGPL-3.0-or-later
/* The answers on the Suggestions tab: what Yes and No send for a person and for a card of groups,
 * and what is said when one does not land. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import { noServerAt } from '../../../test-setup';
import { wordsOf } from '$lib/components/common/toast-pieces';

const mocks = vi.hoisted(() => ({
	toCheck: vi.fn(),
	confirmLookAlikes: vi.fn(),
	rejectLookAlikes: vi.fn(),
	confirmGroups: vi.fn(),
	rejectGroups: vi.fn(),
	sayDifferent: vi.fn(),
	several: vi.fn(),
	decided: vi.fn(),
	show: vi.fn(),
	goto: vi.fn()
}));

vi.mock('$app/state', () => ({
	page: { params: {}, url: new URL('http://sift.test/organize/faces'), state: {} },
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false }
}));
vi.mock('$app/navigation', () => ({ goto: mocks.goto, pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$lib/people/faces.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	toCheck: mocks.toCheck,
	confirmLookAlikes: mocks.confirmLookAlikes,
	rejectLookAlikes: mocks.rejectLookAlikes,
	confirmGroups: mocks.confirmGroups,
	rejectGroups: mocks.rejectGroups,
	sayDifferent: mocks.sayDifferent
}));
vi.mock('$lib/people/people.svelte', async (original) => {
	const real = await original<{ people: object }>();
	return { ...real, people: Object.assign(real.people, { several: mocks.several }) };
});
vi.mock('$lib/organize/organize.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	decided: mocks.decided
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

import Panel from './SuggestionsPanel.svelte';

/* The merge sheet and an uploaded cover ask for creator pictures; no test here is about them. */
noServerAt('/api/creator-art');

const face = (id: string) => ({ track_id: id, asset_id: `a-${id}`, started_ms: 0, ended_ms: 0 });
const PERSON = {
	kind: 'person',
	id: 'p1',
	size: 4,
	person_id: 'p1',
	person_name: 'Wren Halloway',
	best: 0.71,
	faces: [face('f1')]
};
const GROUPS = {
	kind: 'may_be',
	id: 'p1',
	size: 12,
	person_name: 'Wren Halloway',
	best: 0.58,
	faces: [],
	groups: [
		{ pile_id: 'g1', size: 12, likeness: 0.58, ticked: true, faces: [face('c1')], reasons: [] }
	]
};

const PAIR = {
	kind: 'pair',
	id: 'p1:p2',
	size: 1,
	best: 0.624,
	faces: [face('f1')],
	groups: [],
	pair: [
		{ id: 'p1', name: 'Wren Halloway', faces: [face('f1'), face('f2')] },
		{ id: 'p2', name: 'Bryn Calloway', cover_upload_id: 'u1', art: '7', faces: [] }
	]
};

let host: HTMLElement;
let panel: Record<string, unknown> | undefined;

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function render(...items: object[]) {
	mocks.toCheck.mockResolvedValue({ items, total: items.length, offset: 0, small_groups: 0 });
	host = document.body.appendChild(document.createElement('div'));
	panel = mount(Panel, { target: host, props: {} });
	flushSync();
	await settle();
}

const yes = (at = 0) => host.querySelectorAll<HTMLButtonElement>('.answers .lead button')[at];

async function pick(row: string) {
	host
		.querySelector<HTMLButtonElement>('.answers .trail button')
		?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	flushSync();
	const found = [...document.querySelectorAll<HTMLElement>('.ui-menu [role="menuitem"]')].find(
		(one) => words(one) === row
	);
	if (!found) throw new Error(`no row reading ${row}`);
	found.click();
	await settle();
}

const told = () => mocks.decided.mock.calls.map(([said, receipt]) => [wordsOf(said), receipt]);

beforeEach(() => {
	for (const one of Object.values(mocks)) one.mockReset();
});

afterEach(() => {
	if (panel) void unmount(panel);
	panel = undefined;
	document.body.innerHTML = '';
});

describe('a Person', () => {
	it('is named on every face by one Yes, with the way to undo it', async () => {
		mocks.confirmLookAlikes.mockResolvedValue({ changed: 4, offered: 2, decision_id: 'r1' });
		await render(PERSON);
		yes().click();
		await settle();
		expect(mocks.confirmLookAlikes).toHaveBeenCalledWith('p1');
		expect(told()).toEqual([['4 faces are Wren HallowaySift found 2 more matches.', 'r1']]);
	});

	it('is said to be under way where a long Yes goes on as a task', async () => {
		mocks.confirmLookAlikes.mockResolvedValue({ changed: 2444, offered: 0, running: true });
		await render(PERSON);
		yes().click();
		await settle();
		expect(mocks.show).toHaveBeenCalledWith('Confirming 2,444 faces', { tone: 'success' });
		expect(told()).toEqual([]);
	});

	it('is refused on every face by one No', async () => {
		mocks.rejectLookAlikes.mockResolvedValue({ changed: 1 });
		await render(PERSON);
		await pick('No');
		expect(mocks.rejectLookAlikes).toHaveBeenCalledWith('p1');
		expect(told()).toEqual([["Sift won't suggest that face for this Person again", null]]);
	});

	it.each(['No, one at a time', 'Show these faces'])(
		'%s opens the faces themselves',
		async (row) => {
			await render(PERSON);
			await pick(row);
			expect(mocks.goto).toHaveBeenCalledWith('/organize/known-people/p1?show=suggested&via=faces');
			expect(mocks.decided).not.toHaveBeenCalled();
		}
	);
});

describe('whom else a person looks like', () => {
	const like = { ...PERSON, also_like: { id: 'p2', name: 'Bryn Calloway' } };
	const detail = () => host.querySelector<HTMLElement>('.detail');

	it('is said and linked where the likeness is the only reason, which says nothing itself', async () => {
		await render({ ...like, asked: [{ by: 'match', faces: 4 }] });
		expect(words(detail()!)).toBe('Could also be Bryn Calloway.');
		expect(detail()!.querySelector('a')?.getAttribute('href')).toBe('/people/p2');
	});

	it('follows the other reasons, and is left out where there is nobody', async () => {
		const asked = [{ by: 'undone', faces: 4 }];
		await render({ ...like, asked }, { ...PERSON, id: 'p3', asked, also_like: null });
		const said = [...host.querySelectorAll<HTMLElement>('.detail')].map((one) => words(one));
		expect(said).toEqual([
			'4 had a match undone. Could also be Bryn Calloway.',
			'4 had a match undone.'
		]);
	});
});

describe('a card of groups', () => {
	it('sends the ticked groups and the faces it showed', async () => {
		mocks.confirmGroups.mockResolvedValue({ changed: 1, offered: 0, decision_id: 'r2' });
		await render(GROUPS);
		yes().click();
		await settle();
		expect(mocks.confirmGroups).toHaveBeenCalledWith('p1', ['g1'], ['c1']);
		expect(told()).toEqual([['One face is Wren Halloway', 'r2']]);
	});

	it('is refused as a whole', async () => {
		mocks.rejectGroups.mockResolvedValue({ changed: 12, decision_id: 'r3' });
		await render(GROUPS);
		await pick('No');
		expect(mocks.rejectGroups).toHaveBeenCalledWith('p1', ['g1']);
		expect(told()).toEqual([["Sift won't suggest those 12 faces for this Person again", 'r3']]);
	});
});

describe('an answer that did not land', () => {
	it('is said in its own words, and the card can be answered again', async () => {
		const refused = new Error('no');
		mocks.confirmLookAlikes.mockRejectedValue(refused);
		mocks.rejectLookAlikes.mockRejectedValue(refused);
		mocks.confirmGroups.mockRejectedValue(refused);
		mocks.rejectGroups.mockRejectedValue(refused);

		await render(PERSON);
		yes().click();
		await settle();
		await pick('No');
		void unmount(panel!);
		document.body.innerHTML = '';
		await render(GROUPS);
		yes().click();
		await settle();
		await pick('No');

		expect(mocks.show.mock.calls.map(([said]) => said)).toEqual([
			"Sift couldn't confirm those faces",
			"Sift couldn't discard those suggestions",
			"Sift couldn't confirm those faces",
			"Sift couldn't discard those suggestions"
		]);
		expect(yes().disabled).toBe(false);
		expect(mocks.decided).not.toHaveBeenCalled();
	});

	it('holds the other cards while one is on its way', async () => {
		mocks.confirmLookAlikes.mockReturnValue(new Promise(() => {}));
		await render(PERSON, { ...PERSON, id: 'p2', person_name: 'Odo Venne' });
		yes(0).click();
		flushSync();
		expect(words(yes(0))).toBe('Answering\u2026');
		yes(1).click();
		expect(mocks.confirmLookAlikes).toHaveBeenCalledTimes(1);
	});
});

describe('two people who look alike', () => {
	it('are asked about by name, with how alike they are and a way to each', async () => {
		await render(PAIR);
		const said = words(host);
		expect(said).toContain(`Are ${PAIR.pair[0].name} and ${PAIR.pair[1].name} the same person?`);
		expect(said).toContain('Their faces are 62% similar.');
		const links = [...host.querySelectorAll('li a')].map((one) => one.getAttribute('href'));
		// Somebody with no face named as them stands as their own picture, with no faces to open.
		expect(links).toEqual(['/organize/known-people/p1?via=faces', '/people/p1', '/people/p2']);
	});

	it('are kept apart by the No, with the way to undo it', async () => {
		mocks.sayDifferent.mockResolvedValue({ changed: 1, decision_id: 'r9' });
		await render(PAIR);
		await pick('Different people');
		expect(mocks.sayDifferent).toHaveBeenCalledWith('p1', 'p2');
		expect(told()).toEqual([
			['You said Wren Halloway and Bryn Calloway are different people', 'r9']
		]);
	});

	it('say so when the answer does not land', async () => {
		mocks.sayDifferent.mockRejectedValue(new Error('down'));
		await render(PAIR);
		await pick('Different people');
		expect(mocks.show).toHaveBeenCalledWith("Sift couldn't save that answer", { tone: 'error' });
		expect(mocks.decided).not.toHaveBeenCalled();
	});

	it('open the merge sheet over the two for a Yes, and nothing is stored', async () => {
		mocks.several.mockResolvedValue([]);
		await render(PAIR);
		yes().click();
		await settle();
		expect(mocks.several).toHaveBeenCalledWith(['p1', 'p2']);
		expect(document.querySelector('.merge-sheet')).not.toBeNull();
		expect(mocks.sayDifferent).not.toHaveBeenCalled();
		expect(mocks.decided).not.toHaveBeenCalled();
	});
});
