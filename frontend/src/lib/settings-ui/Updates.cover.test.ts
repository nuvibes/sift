/* The Updates pane when an install is refused or a notice was hidden, and the release notes'
 * lists and code. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { ApiError } from '$lib/api/client';
import type { UpdateOutcome } from '$lib/bridge';
import { jobChanges } from '$lib/library/changes.svelte';
import { updates, type UpdateState } from '$lib/shell/updates.svelte';
import Updates from './Updates.svelte';
import { COPY } from './Updates.search';

const mocks = vi.hoisted(() => ({
	get: vi.fn(),
	post: vi.fn(),
	fetchSettings: vi.fn(),
	saveSettings: vi.fn(),
	followSwitch: vi.fn(),
	pressTask: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/api/client', async (original) => ({
	...(await original<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: mocks.fetchSettings,
	saveSettings: mocks.saveSettings
}));
vi.mock('./follow-switch', () => ({ followSwitch: mocks.followSwitch }));
vi.mock('$lib/shell/health', async (original) => ({
	...(await original<typeof import('$lib/shell/health')>()),
	serverBootId: async () => 'run-1'
}));
vi.mock('$lib/jobs/tasks.svelte', () => ({ pressTask: mocks.pressTask }));
/* The groups with their own reads and their own test files, stood in for here. */
vi.mock('./DatabaseEngine.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));
vi.mock('./DownloadTools.svelte', async () => ({
	default: (await import('$lib/components/AssetModalStub.test.svelte')).default
}));

const HIDDEN_KEY = 'updates.dismissed_version';
const STATE: UpdateState = {
	current_version: '1.4.0',
	latest_version: '1.5.0',
	update_available: true,
	notes: '',
	installed_notes: '',
	release_page: '',
	last_checked: 0,
	dismissed: false,
	last_check: null
};

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
/* What the check answers. */
let check: UpdateState;

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(answer: UpdateState = STATE) {
	check = answer;
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Updates, { target: host });
	await settle();
}

function button(named: string, within: ParentNode = document): HTMLButtonElement {
	const found = [...within.querySelectorAll('button')].find(
		(one) => (one.querySelector('.label') ?? one).textContent?.trim() === named
	);
	if (!found) throw new Error(`no button ${named} in: ${document.body.textContent}`);
	return found;
}

async function press(named: string, within: ParentNode = document) {
	button(named, within).click();
	await settle();
}

const checksAsked = () => mocks.get.mock.calls.filter(([path]) => path === '/update/check').length;

beforeEach(() => {
	updates.state = null;
	updates.loaded = false;
	updates.unavailable = false;
	updates.here = null;
	mocks.get.mockImplementation(async (path: string) => {
		if (path === '/update/check') return { ...check };
		if (path === '/update/version') return { version: '1.4.0' };
		if (path === '/desktop') {
			return { has_app: true, machine: 'ATTIC', starts_with_windows: null, sharing: null };
		}
		throw new Error(`nothing answers ${path}`);
	});
	mocks.fetchSettings.mockResolvedValue([]);
	mocks.saveSettings.mockResolvedValue(undefined);
	mocks.followSwitch.mockResolvedValue(true);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	delete window.sift;
	vi.unstubAllGlobals();
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('installing on the computer running Sift', () => {
	async function installThere() {
		await draw();
		await press(COPY.there.action('1.5.0', 'ATTIC'));
		await press(
			COPY.there.confirm.confirm,
			document.querySelector<HTMLElement>('[role="alertdialog"]')!
		);
	}

	it.each([
		['the sentence of the server', new ApiError(409, 'Conflict', 'The app there is closed.')],
		['that it failed', new Error('down')]
	])('says %s when the ask is refused, and offers it again', async (_what, refusal) => {
		mocks.post.mockRejectedValue(refusal);
		await installThere();

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(
			refusal instanceof ApiError ? 'The app there is closed.' : COPY.refusals.failed,
			{ tone: 'error', failure: expect.anything() }
		);
		expect(mocks.followSwitch).not.toHaveBeenCalled();
		expect(button(COPY.there.action('1.5.0', 'ATTIC')).disabled).toBe(false);
	});

	it('loads the page again once the new run answers', async () => {
		const reload = vi.fn();
		vi.stubGlobal('location', { ...window.location, reload });
		mocks.post.mockResolvedValue({ ok: true, version: '1.5.0', reason: null });
		mocks.followSwitch.mockImplementation(
			async (before: string, { arrive }: { arrive: () => void }) => {
				expect(before).toBe('run-1');
				arrive();
				return true;
			}
		);
		await installThere();

		expect(reload).toHaveBeenCalledOnce();
		expect(mocks.show).not.toHaveBeenCalled();
	});
});

describe('installing in this window', () => {
	it.each<[string, UpdateOutcome, string]>([
		['the reason', { ok: false, reason: 'unverified' }, COPY.refusals.unverified],
		['that it failed without one', { ok: false }, COPY.refusals.failed]
	])('says %s when the installer did not open', async (_what, outcome, sentence) => {
		window.sift = { applyUpdate: async () => outcome };
		await draw();

		await press(COPY.downloadInstall('1.5.0'));

		expect(mocks.show).toHaveBeenCalledExactlyOnceWith(sentence, {
			tone: 'error'
		});
		expect(button(COPY.downloadInstall('1.5.0')).disabled).toBe(false);
	});
});

describe('what is drawn', () => {
	it('says a copy run from source is from source', async () => {
		await draw({ ...STATE, current_version: '' });

		expect(host.querySelector('.running strong')?.textContent).toBe(`Sift ${COPY.fromSource}`);
	});

	it("draws the notes' numbered list, their code and a block of it", async () => {
		await draw({
			...STATE,
			notes: 'Run `sift --help`.\n\n1. Close Sift\n2. Open Sift\n\n```\nsift start\n```'
		});

		const notes = host.querySelector('.notes-body');
		expect(notes?.querySelector('p code')?.textContent).toBe('sift --help');
		expect(
			[...(notes?.querySelectorAll('ol li') ?? [])].map((one) => one.textContent?.trim())
		).toEqual(['Close Sift', 'Open Sift']);
		expect(notes?.querySelector('pre')?.textContent).toBe('sift start');
	});
});

describe('a notice that was hidden', () => {
	it('says so, and is unhidden from its own row', async () => {
		mocks.fetchSettings.mockResolvedValue([
			{ name: 'Updates', settings: [{ key: HIDDEN_KEY, value: '1.5.0', default: '' }] }
		]);
		await draw({ ...STATE, dismissed: true });
		expect(host.textContent).toContain(COPY.hidden);
		expect(document.getElementById(HIDDEN_KEY)?.textContent).toContain(
			COPY.hiddenRow.help('1.5.0')
		);
		check = STATE;

		await press(COPY.hiddenRow.button);

		expect(mocks.saveSettings).toHaveBeenCalledExactlyOnceWith({ [HIDDEN_KEY]: '' });
		expect(document.getElementById(HIDDEN_KEY)).toBeNull();
		expect(host.textContent).not.toContain(COPY.hidden);
		expect(button(COPY.hide)).toBeDefined();
	});
});

describe('Check now', () => {
	it('reads the answer as the check moves, and not for work it did not ask for', async () => {
		mocks.fetchSettings.mockResolvedValue([
			{
				name: 'Tasks',
				settings: [{ key: 'tasks.update-check.when', value: 'press', default: 'work' }]
			}
		]);
		mocks.pressTask.mockResolvedValue(true);
		await draw({ ...STATE, update_available: false, latest_version: null });
		jobChanges.changed();
		await settle();
		expect(checksAsked()).toBe(1);

		await press(COPY.checking.now);
		expect(mocks.pressTask).toHaveBeenCalledExactlyOnceWith('update-check', 'now');
		check = { ...STATE, last_checked: 1_760_000_000 };
		jobChanges.changed();
		await settle();

		expect(checksAsked()).toBe(2);
		expect(host.textContent).toContain(COPY.available('1.5.0'));
		expect(button(COPY.checking.now).disabled).toBe(false);
	});
});
