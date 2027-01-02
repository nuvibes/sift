import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import ShareDialog from './ShareDialog.svelte';
import { api } from '$lib/api/client';
import type { Grant, ShareableUser, ShareTarget } from '$lib/library/sharing';
import { ONE_GUEST_EACH } from '$lib/library/sharing-marks';
import { ApiError } from '$lib/api/client';
import { libraryChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { wordsOf, type ToastPiece } from '$lib/components/common/toast-pieces';

const mocks = vi.hoisted(() => ({
	fetchUsers: vi.fn(),
	fetchGrants: vi.fn(),
	fetchSources: vi.fn(),
	fetchVaultSources: vi.fn(),
	unhide: vi.fn(),
	put: vi.fn()
}));

vi.mock('$lib/library/sharing', async () => {
	const actual =
		await vi.importActual<typeof import('$lib/library/sharing')>('$lib/library/sharing');
	return {
		...actual,
		fetchUsers: mocks.fetchUsers,
		fetchGrants: mocks.fetchGrants,
		fetchSources: mocks.fetchSources,
		fetchVaultSources: mocks.fetchVaultSources,
		unhide: mocks.unhide,
		put: mocks.put
	};
});
vi.mock('$lib/library/guest-groups', async () => {
	const actual = await vi.importActual<typeof import('$lib/library/guest-groups')>(
		'$lib/library/guest-groups'
	);
	return { ...actual, fetchGroups: async () => [], fetchGroupGrants: async () => [] };
});

const settings = vi.hoisted(() => ({ openSettings: vi.fn() }));
vi.mock('$lib/settings-ui/settings-view', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/settings-ui/settings-view')>()),
	openSettings: settings.openSettings
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

const counts = vi.hoisted(() => ({ loadCounts: vi.fn() }));
vi.mock('$lib/entity/related.svelte', async () => {
	const actual = await vi.importActual<typeof import('$lib/entity/related.svelte')>(
		'$lib/entity/related.svelte'
	);
	return { ...actual, loadCounts: counts.loadCounts };
});

const ADMIN: ShareableUser = { id: 'u1', username: 'kate', role: 'admin', disabled: false };
const GUEST: ShareableUser = { id: 'u2', username: 'sam', role: 'guest', disabled: false };

const TARGET: ShareTarget = { type: 'item', id: 'a1', label: 'holiday.mp4' };
const OTHER: ShareTarget = { type: 'item', id: 'a2', label: 'birthday.mp4' };
const THIRD: ShareTarget = { type: 'item', id: 'a3', label: 'wedding.mp4' };

let host: HTMLElement;

async function open(users: ShareableUser[], grants: Grant[][], targets: ShareTarget[] = [TARGET]) {
	mocks.fetchUsers.mockResolvedValue(users);
	mocks.fetchGrants.mockImplementation(async (target: ShareTarget) => {
		const index = targets.findIndex((each) => each.id === target.id);
		return grants[index] ?? [];
	});
	host = document.createElement('div');
	document.body.append(host);
	mount(ShareDialog, { target: host, props: { open: true, targets } });
	flushSync();
	await tick();
	await tick();
	flushSync();
}

function panel(): HTMLElement | null {
	return document.querySelector('.share-sheet');
}

function text(): string {
	return panel()?.textContent ?? '';
}

function standingShown(): string[] {
	return [...(panel()?.querySelectorAll('.standing') ?? [])].map((each) =>
		(each.textContent ?? '').replace(/\s+/g, ' ').trim()
	);
}

function button(label: string): HTMLButtonElement | undefined {
	return [...(panel()?.querySelectorAll('button') ?? [])].find((each) =>
		each.textContent?.includes(label)
	);
}

async function press(label: string) {
	button(label)?.click();
	await tick();
	flushSync();
}

function choices(): HTMLButtonElement[] {
	return [...(panel()?.querySelectorAll<HTMLButtonElement>('.choices button') ?? [])];
}

function chosen(): string {
	const lit = choices().find((one) => one.getAttribute('aria-pressed') === 'true');
	if (!lit) return 'none';
	return lit.classList.contains('restrict') ? 'Restricted' : 'Shared';
}

async function choose(answer: 'Shared' | 'Restricted' | 'none') {
	const [share, restrict] = choices();
	expect(share, 'there are no buttons to press').toBeTruthy();
	const target =
		answer === 'Shared'
			? share
			: answer === 'Restricted'
				? restrict
				: choices().find((one) => one.getAttribute('aria-pressed') === 'true');
	expect(target, `nothing to press for ${answer}`).toBeTruthy();
	target?.click();
	await tick();
	flushSync();
}

beforeEach(() => {
	mocks.fetchUsers.mockReset();
	mocks.fetchGrants.mockReset();
	mocks.fetchSources.mockReset();
	mocks.fetchSources.mockResolvedValue([]);
	mocks.fetchVaultSources.mockReset();
	mocks.fetchVaultSources.mockResolvedValue([]);
	mocks.unhide.mockReset();
	mocks.unhide.mockResolvedValue(undefined);
	mocks.put.mockReset();
	mocks.put.mockResolvedValue(undefined);
});

afterEach(() => {
	host?.remove();
	document.body.innerHTML = '';
});

describe('the three words', () => {
	it('says Not shared when nothing has been shared', async () => {
		await open([ADMIN, GUEST], [[]]);

		expect(text()).toContain('sam');
		expect(standingShown()).toEqual(['Not shared']);
	});

	it('says Shared once a share names them', async () => {
		await open(
			[ADMIN, GUEST],
			[
				[
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'share',
						created_at: 0,
						direct: true,
						through: []
					}
				]
			]
		);

		expect(standingShown()).toEqual(['Shared']);
	});

	it('says Restricted when they hold both, because that is what the server resolves to', async () => {
		await open(
			[ADMIN, GUEST],
			[
				[
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'share',
						created_at: 0,
						direct: true,
						through: []
					},
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'restrict',
						created_at: 1,
						direct: true,
						through: []
					}
				]
			]
		);

		expect(standingShown()).toEqual(['Restricted']);
	});

	it('explains under the rows that Restricted is a promise, and how to open one file', async () => {
		await open([ADMIN, GUEST], [[]]);

		const notes = [...(panel()?.querySelectorAll('.note') ?? [])].map((one) => one.textContent);
		expect(notes[0]?.replace(/\s+/g, ' ').trim()).toBe(
			'A guest set to Restricted can never see holiday.mp4, even if you later share a folder or Tag that includes it.'
		);
		expect(notes[1]).toContain(
			"To share one file from a restricted folder, remove the folder's restriction first"
		);
		expect(panel()?.querySelector('.rows-box ~ .note')).not.toBeNull();
	});

	it('names several things by how many there are in the note about Restricted', async () => {
		await open([ADMIN, GUEST], [[], []], [TARGET, OTHER]);

		expect(panel()?.querySelector('.note')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
			'A guest set to Restricted can never see these 2 files, even if you later share a folder or Tag that includes them.'
		);
	});

	it('says that people using the same guest see and control each other\u2019s players', async () => {
		await open([ADMIN, GUEST], [[]]);

		const notes = [...(panel()?.querySelectorAll('.note') ?? [])].map((one) => one.textContent);
		expect(notes).toContain(ONE_GUEST_EACH);
		expect(ONE_GUEST_EACH).toBe(
			"Create a separate guest for each person. People who share a guest account can see and control each other's players."
		);
	});

	it('offers the answers as a pair of buttons, Share and Restrict, never a menu', async () => {
		await open([ADMIN, GUEST], [[]]);

		expect(chosen()).toBe('none');
		expect(choices().map((one) => one.textContent?.replace(/[^A-Za-z]/g, ''))).toEqual([
			'Share',
			'Restrict'
		]);
		expect(panel()?.querySelector('.ui-select')).toBeNull();
	});

	it('says Mixed when the things it is open on do not agree', async () => {
		await open(
			[ADMIN, GUEST],
			[
				[
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'share',
						created_at: 0,
						direct: true,
						through: []
					}
				],
				[]
			],
			[TARGET, OTHER]
		);

		expect(standingShown()).toEqual(['Mixed']);
		expect(chosen(), 'a disagreeing selection lights neither').toBe('none');
	});
});

describe('where the answer came from', () => {
	it('names the thing each grant was made on', async () => {
		mocks.fetchSources.mockResolvedValue([
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'share',
				source_type: 'folder',
				source_id: 'f1',
				source_name: 'Holiday',
				here: false,
				decides: false
			},
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'restrict',
				source_type: 'tag',
				source_id: 't1',
				source_name: 'private',
				here: false,
				decides: true
			}
		]);
		await open([ADMIN, GUEST], [[]]);

		expect(text().replace(/\s+/g, ' ')).toContain('Shared by the folder Holiday');
		expect(text().replace(/\s+/g, ' ')).toContain('Restricted by the Tag private');
	});

	it('says what the user can actually do, not only what was written here', async () => {
		mocks.fetchSources.mockResolvedValue([
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'share',
				source_type: 'folder',
				source_id: 'f1',
				source_name: 'Holiday',
				here: false,
				decides: true
			}
		]);
		await open([ADMIN, GUEST], [[]]);

		expect(standingShown()).toEqual(['Shared']);
		expect(chosen()).toBe('none');
		expect(choices()[0].classList.contains('reached')).toBe(true);
		expect(choices()[1].classList.contains('reached')).toBe(false);
	});

	it('previews what is left when the local decision is taken off', async () => {
		mocks.fetchSources.mockResolvedValue([
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'share',
				source_type: 'item',
				source_id: 'a1',
				source_name: null,
				here: true,
				decides: true
			},
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'share',
				source_type: 'folder',
				source_id: 'f1',
				source_name: 'Holiday',
				here: false,
				decides: false
			}
		]);
		await open(
			[ADMIN, GUEST],
			[
				[
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'share',
						created_at: 0,
						direct: true,
						through: []
					}
				]
			]
		);
		expect(standingShown()).toEqual(['Shared']);

		await choose('none');

		expect(standingShown()).toEqual(['Shared']);
		expect(chosen()).toBe('none');
		expect(text()).not.toContain('on this file itself');
	});

	it('greys out the grant that lost, and keeps the one in force in its colour', async () => {
		mocks.fetchSources.mockResolvedValue([
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'share',
				source_type: 'folder',
				source_id: 'f1',
				source_name: 'Holiday',
				here: false,
				decides: false
			},
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'restrict',
				source_type: 'item',
				source_id: 'a1',
				source_name: null,
				here: true,
				decides: true
			}
		]);
		await open([ADMIN, GUEST], [[]]);

		const beaten = panel()?.querySelectorAll('.reason.beaten') ?? [];
		expect(beaten).toHaveLength(1);
		expect(beaten[0].textContent).toContain('Shared');
		expect(panel()?.querySelectorAll('.reason:not(.beaten)')).toHaveLength(1);
	});

	it('names the thing itself rather than repeating its name back', async () => {
		mocks.fetchSources.mockResolvedValue([
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'share',
				source_type: 'item',
				source_id: 'a1',
				source_name: null,
				here: true,
				decides: true
			}
		]);
		await open([ADMIN, GUEST], [[]]);

		expect(text().replace(/\s+/g, ' ')).toContain('Shared on this file itself');
	});

	it('asks nothing when it is open on several things', async () => {
		await open([ADMIN, GUEST], [[], []], [TARGET, OTHER]);

		expect(mocks.fetchSources).not.toHaveBeenCalled();
	});
});

describe('what it says it is acting on', () => {
	it('names one thing', async () => {
		await open([ADMIN, GUEST], [[]]);
		expect(text()).toContain('holiday.mp4');
	});

	it('counts several rather than listing them', async () => {
		await open([ADMIN, GUEST], [[], []], [TARGET, OTHER]);
		expect(text()).toContain('2 files');
	});
});

describe('who it offers', () => {
	it('lists guests and not admins', async () => {
		await open([ADMIN, GUEST], [[]]);

		expect(text()).toContain('sam');
		expect(text()).not.toContain('kate');
	});

	it('says where guests come from when there are none', async () => {
		await open([ADMIN], [[]]);

		expect(text()).toContain("You don't have any guests yet");
		expect(text()).toContain('User Management');
	});
});

describe('the way to User Management', () => {
	const link = () => panel()?.querySelector<HTMLAnchorElement>('a.setting-link');
	const question = () => document.querySelector('[role="alertdialog"]');
	const answer = async (word: string) => {
		const pressed = [...(question()?.querySelectorAll('button') ?? [])].find((one) =>
			one.textContent?.includes(word)
		);
		pressed?.click();
		await tick();
		flushSync();
	};
	const follow = async () => {
		link()?.click();
		await tick();
		flushSync();
	};

	beforeEach(() => settings.openSettings.mockClear());

	it('takes the panel away, since Settings opens under it', async () => {
		await open([ADMIN], [[]]);
		await follow();
		expect(settings.openSettings).toHaveBeenCalledWith('users', undefined, undefined, undefined);
		await vi.waitFor(() => expect(panel()).toBeNull());
	});

	it('asks before choices not applied are lost, and stays on Cancel', async () => {
		await open([ADMIN, { ...GUEST, disabled: true }], [[]]);
		await choose('Shared');
		await follow();
		expect(question()?.textContent).toContain('You have 1 unsaved change.');
		expect(settings.openSettings).not.toHaveBeenCalled();

		await answer('Cancel');
		expect(settings.openSettings).not.toHaveBeenCalled();
		expect(standingShown()).toEqual(['Shared']);

		await follow();
		await answer('Leave');
		expect(settings.openSettings).toHaveBeenCalledOnce();
		expect(mocks.put).not.toHaveBeenCalled();
		await vi.waitFor(() => expect(panel()).toBeNull());
	});
});

describe('pressing the controls', () => {
	it('writes nothing until Apply', async () => {
		await open([ADMIN, GUEST], [[]]);

		await choose('Shared');

		expect(mocks.put).not.toHaveBeenCalled();
		expect(standingShown()).toEqual(['Shared']);
	});

	it('applies the chosen word, once, to the thing it is open on', async () => {
		await open([ADMIN, GUEST], [[]]);

		await choose('Shared');
		await press('Apply');

		expect(mocks.put).toHaveBeenCalledTimes(1);
		expect(mocks.put).toHaveBeenCalledWith(TARGET, 'u2', 'shared', []);
	});

	it('says where to follow a change a task finishes, and only then', async () => {
		vi.mocked(toasts.show).mockClear();
		for (const task of [true, false]) {
			mocks.put.mockResolvedValueOnce(task);
			await open([ADMIN, GUEST], [[]]);
			await choose('Restricted');
			await press('Apply');
			await vi.waitFor(() => expect(panel()).toBeNull());
		}

		const said = vi.mocked(toasts.show).mock.calls.map(([one]) => wordsOf(one as ToastPiece[]));
		expect(said).toEqual([
			expect.stringMatching(/ changed for sam\. Activity shows the task\.$/),
			expect.stringMatching(/ changed for sam$/)
		]);
	});

	it("says the server's own sentence where a change is refused with one", async () => {
		const why = 'That guest was deleted while this was open.';
		vi.mocked(toasts.show).mockClear();
		mocks.put.mockRejectedValueOnce(new ApiError(409, why, why, undefined, false, true));
		await open([ADMIN, GUEST], [[]]);
		await choose('Shared');
		await press('Apply');

		await vi.waitFor(() =>
			expect(vi.mocked(toasts.show).mock.calls.map(([one]) => one)).toEqual([why])
		);
	});

	it('applies it to every one of them in one request when it is open on several', async () => {
		const sent = vi.spyOn(api, 'put').mockResolvedValue(undefined);
		await open([ADMIN, GUEST], [[], [], []], [TARGET, OTHER, THIRD]);

		await choose('Shared');
		await press('Apply');

		expect(sent.mock.calls).toEqual([
			[
				'/sharing/selection',
				{
					body: {
						things: ['a1', 'a2', 'a3'].map((id) => ({ object_type: 'item', object_id: id })),
						subject_user_id: 'u2',
						effect: 'share'
					}
				}
			]
		]);
		expect(mocks.put).not.toHaveBeenCalled();
		sent.mockRestore();
	});

	it('lands on Private when the lit button is pressed again', async () => {
		await open(
			[ADMIN, GUEST],
			[
				[
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'restrict',
						created_at: 0,
						direct: true,
						through: []
					}
				]
			]
		);

		await choose('none');
		await press('Apply');

		expect(mocks.put).toHaveBeenCalledWith(TARGET, 'u2', 'private', [
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'restrict',
				created_at: 0,
				direct: true,
				through: []
			}
		]);
	});

	it('moves straight across rather than needing the other one turned off first', async () => {
		await open(
			[ADMIN, GUEST],
			[
				[
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'restrict',
						created_at: 0,
						direct: true,
						through: []
					}
				]
			]
		);

		await choose('Shared');
		await press('Apply');

		expect(mocks.put).toHaveBeenCalledTimes(1);
		expect(mocks.put.mock.calls[0][2]).toBe('shared');
	});

	it('writes nothing when the choice is put back where it started', async () => {
		await open([ADMIN, GUEST], [[]]);

		await choose('Shared');
		await choose('none');
		await press('Apply');

		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('counts what has been chosen and not yet saved', async () => {
		await open([ADMIN, GUEST], [[]]);
		await choose('Restricted');

		expect(button('Apply')?.textContent).toContain('(1)');
	});

	it('throws the staged decision away on Cancel', async () => {
		await open([ADMIN, GUEST], [[]]);

		await choose('Shared');
		await press('Cancel');

		expect(mocks.put).not.toHaveBeenCalled();
	});

	it('lights the button for what is set here', async () => {
		await open(
			[ADMIN, GUEST],
			[
				[
					{
						subject_user_id: 'u2',
						username: 'sam',
						effect: 'share',
						created_at: 0,
						direct: true,
						through: []
					}
				]
			]
		);

		expect(chosen()).toBe('Shared');
	});
});

describe('what is hiding this', () => {
	it('names the thing whose flag is doing it', async () => {
		mocks.fetchVaultSources.mockResolvedValue([
			{ source_type: 'folder', source_id: 'f1', source_name: 'Holiday', here: false }
		]);
		await open([ADMIN, GUEST], [[]]);

		expect(text()).toContain('Hidden');
		expect(text(), 'the panel says hidden without saying by what').toContain(
			'by the folder Holiday'
		);
	});

	it('draws the mark solid where the switch is on this very thing', async () => {
		mocks.fetchVaultSources.mockResolvedValue([
			{ source_type: 'item', source_id: 'a1', source_name: null, here: true }
		]);
		await open([ADMIN, GUEST], [[]]);

		expect(panel()?.querySelector('.hidden-by .icon.filled')).not.toBeNull();
		expect(text()).toContain(
			"To share one file from a restricted folder, remove the folder's restriction first"
		);
	});

	it('draws it hollow when the switch is somewhere above', async () => {
		mocks.fetchVaultSources.mockResolvedValue([
			{ source_type: 'person', source_id: 'p1', source_name: 'Reya Solberg', here: false }
		]);
		await open([ADMIN, GUEST], [[]]);

		expect(panel()?.querySelector('.hidden-by .icon')).not.toBeNull();
		expect(
			panel()?.querySelector('.hidden-by .icon.filled'),
			'a decision made above this file is drawn as though it were made on it'
		).toBeNull();
		expect(text()).toContain('by the Person Reya Solberg');
	});

	it('says nothing at all about an ordinary file', async () => {
		await open([ADMIN, GUEST], [[]]);

		expect(panel()?.querySelector('.hidden-by')).toBeNull();
		expect(text()).not.toContain('Hidden');
	});

	it('does not ask across a selection, where the answer differs per file', async () => {
		await open([ADMIN, GUEST], [[], []], [TARGET, OTHER]);

		expect(mocks.fetchVaultSources).not.toHaveBeenCalled();
	});
});

describe('acting on what is hiding this', () => {
	const FOLDER = {
		source_type: 'folder' as const,
		source_id: 'f1',
		source_name: 'Holiday',
		here: false
	};

	it('offers a way out on the line that names the thing', async () => {
		mocks.fetchVaultSources.mockResolvedValue([FOLDER]);
		await open([ADMIN, GUEST], [[]]);

		const out = panel()?.querySelector('.hidden-by button');
		expect(out, 'the panel says what is hiding this and offers no way to undo it').not.toBeNull();

		(out as HTMLButtonElement).click();
		await tick();

		expect(mocks.unhide).toHaveBeenCalledWith(expect.objectContaining({ source_id: 'f1' }));
	});

	it('takes the line away once the thing is out', async () => {
		mocks.fetchVaultSources.mockResolvedValue([FOLDER]);
		await open([ADMIN, GUEST], [[]]);

		(panel()?.querySelector('.hidden-by button') as HTMLButtonElement).click();
		await tick();
		await tick();
		flushSync();

		expect(panel()?.querySelector('.hidden-by')).toBeNull();
	});

	it('leads to the folder that did it, opened in Browse', async () => {
		mocks.fetchVaultSources.mockResolvedValue([FOLDER]);
		await open([ADMIN, GUEST], [[]]);

		const link = panel()?.querySelector('a.named');
		expect(link?.getAttribute('href')).toBe('/browse?folders=f1');
		expect(link?.textContent).toContain('Holiday');
	});

	it('links a person, so the line is a way to them', async () => {
		mocks.fetchVaultSources.mockResolvedValue([
			{ source_type: 'person', source_id: 'p1', source_name: 'Reya Solberg', here: false }
		]);
		await open([ADMIN, GUEST], [[]]);

		const link = panel()?.querySelector('a.named') as HTMLAnchorElement | null;
		expect(link?.getAttribute('href')).toBe('/people/p1');
		expect(link?.textContent).toContain('Reya Solberg');
	});
});

describe('a site that holds Sites within it', () => {
	it('says how many the decision reaches, in the words its card says', async () => {
		counts.loadCounts.mockResolvedValue({ files: 0, sites_within: 3 });
		await open([ADMIN, GUEST], [[]], [{ type: 'site', id: 's1', label: 'Northlight Media' }]);

		expect(text()).toContain('Includes the 3 Sites within it');
	});

	it('says nothing at all about an ordinary site', async () => {
		counts.loadCounts.mockResolvedValue({ files: 4, sites_within: 0 });
		await open([ADMIN, GUEST], [[]], [{ type: 'site', id: 's2', label: 'Solo Site' }]);

		expect(panel()?.querySelector('.reaches')).toBeNull();
	});
});

describe('a change of the library while the panel is open', () => {
	const shared = (effect: Grant['effect']): Grant => ({
		subject_user_id: 'u2',
		username: 'sam',
		effect,
		created_at: 0,
		direct: true,
		through: []
	});
	const settle = async () => {
		for (let turn = 0; turn < 6; turn += 1) {
			await tick();
			flushSync();
		}
	};
	const elsewhere = async () => {
		libraryChanges.changed();
		await settle();
	};

	it('says what was shared elsewhere, and who has come since', async () => {
		await open([ADMIN, GUEST], [[]]);
		expect(standingShown()).toEqual(['Not shared']);

		mocks.fetchUsers.mockResolvedValue([ADMIN, GUEST, { ...GUEST, id: 'u3', username: 'alex' }]);
		mocks.fetchGrants.mockResolvedValue([shared('share')]);
		await elsewhere();

		expect(text()).toContain('alex');
		expect(standingShown()).toEqual(['Shared', 'Not shared']);
	});

	it('drops what it read when it has been opened on something else meanwhile', async () => {
		let land: (grants: Grant[]) => void = () => {};
		mocks.fetchUsers.mockResolvedValue([ADMIN, GUEST]);
		mocks.fetchGrants.mockResolvedValue([]);
		host = document.createElement('div');
		document.body.append(host);
		const props = reactiveProps({ open: true, targets: [TARGET] });
		mount(ShareDialog, { target: host, props });
		await settle();

		mocks.fetchGrants.mockImplementationOnce(() => new Promise((done) => (land = done)));
		await elsewhere();
		props.targets = [OTHER];
		await settle();
		land([shared('share')]);
		await settle();

		expect(standingShown()).toEqual(['Not shared']);
	});
});

describe('opened on something else while the first thing is still being read', () => {
	const settle = async () => {
		for (let turn = 0; turn < 6; turn += 1) {
			await tick();
			flushSync();
		}
	};

	it('keeps a choice not applied when the same things are handed over again', async () => {
		mocks.fetchUsers.mockResolvedValue([ADMIN, GUEST]);
		mocks.fetchGrants.mockResolvedValue([]);
		host = document.createElement('div');
		document.body.append(host);
		const props = reactiveProps({ open: true, targets: [TARGET] });
		mount(ShareDialog, { target: host, props });
		await settle();
		await choose('Shared');
		expect(chosen()).toBe('Shared');

		props.targets = [{ ...TARGET }];
		await settle();
		expect(chosen()).toBe('Shared');

		props.targets = [OTHER];
		await settle();
		expect(chosen()).toBe('none');
	});

	it("keeps the open thing's rules, whichever answer comes last", async () => {
		const landing: Record<string, (grants: Grant[]) => void> = {};
		mocks.fetchUsers.mockResolvedValue([ADMIN, GUEST]);
		mocks.fetchGrants.mockImplementation(
			(target: ShareTarget) =>
				new Promise((land: (grants: Grant[]) => void) => (landing[String(target.id)] = land))
		);
		host = document.createElement('div');
		document.body.append(host);
		const props = reactiveProps({ open: true, targets: [TARGET] });
		mount(ShareDialog, { target: host, props });
		await settle();
		props.targets = [OTHER];
		await settle();

		landing[String(OTHER.id)]([]);
		await settle();
		expect(standingShown()).toEqual(['Not shared']);
		landing[String(TARGET.id)]([
			{
				subject_user_id: 'u2',
				username: 'sam',
				effect: 'share',
				created_at: 0,
				direct: true,
				through: []
			}
		]);
		await settle();
		expect(standingShown()).toEqual(['Not shared']);
	});
});
