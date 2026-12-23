import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { api } from '$lib/api/client';
import { updates, type UpdateState } from '$lib/shell/updates.svelte';
import Updates from './Updates.svelte';

/* After Check now the pane says what the check found, in the server's sentence: a check that could
 * not read the list of releases never reads like one that found nothing newer. */

const viewer = vi.hoisted(() => ({ isAdmin: true }));
vi.mock('$lib/shell/session.svelte', () => ({ session: viewer }));
vi.mock('./follow-switch', () => ({ followSwitch: vi.fn(() => new Promise<boolean>(() => {})) }));
vi.mock('$lib/shell/health', async (actual) => ({
	...(await actual<typeof import('$lib/shell/health')>()),
	serverBootId: async () => 'run-1',
	sqliteEngine: async () => ({ version: '3.50.4', fixed: false })
}));
vi.mock('$lib/jobs/tasks.svelte', () => ({
	taskList: {
		row: () => undefined,
		pressing: {},
		failed: false,
		ensure: async () => {},
		setWhen: async () => {}
	},
	pressTask: vi.fn(async () => true)
}));

const UNREAD = "Sift couldn't read the list of Sift releases.";
const NOW = Math.floor(Date.now() / 1000);

const NEVER_CHECKED: UpdateState = {
	current_version: '1.4.0',
	latest_version: null,
	update_available: false,
	notes: '',
	installed_notes: '',
	release_page: '',
	last_checked: 0,
	dismissed: false,
	last_check: null
};

let host: HTMLElement;

function show(state: UpdateState): void {
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/update/version') return { version: '1.4.0' } as never;
		throw new Error('offline');
	});
	vi.spyOn(updates, 'load').mockImplementation(async () => {
		updates.state = state;
		updates.loaded = true;
	});
	host = document.createElement('div');
	document.body.append(host);
	mount(Updates, { target: host });
	flushSync();
}

/* The check's time moves: the answer the pane reads again after Check now's run. */
function checked(state: Partial<UpdateState>): void {
	updates.state = { ...NEVER_CHECKED, last_checked: NOW, ...state };
	flushSync();
}

const text = () => host.textContent ?? '';

beforeEach(() => {
	viewer.isAdmin = true;
	updates.state = null;
	updates.loaded = false;
	updates.unavailable = false;
	updates.here = null;
});

afterEach(() => {
	vi.restoreAllMocks();
	host?.remove();
	document.body.innerHTML = '';
});

describe('what the last check found', () => {
	it('says the feed could not be read, and nothing that reads as up to date', () => {
		show(NEVER_CHECKED);
		checked({ last_check: UNREAD });

		expect(text()).toContain(UNREAD);
		expect(text()).toContain('Last checked');
		expect(text()).not.toContain('up to date');
	});

	it('says the server sentence even where an earlier check learned the newest version', () => {
		show(NEVER_CHECKED);
		checked({ latest_version: '1.4.0', last_check: UNREAD });

		expect(text()).toContain(UNREAD);
		expect(text()).not.toContain('up to date');
	});

	it('says up to date when the check read the list and nothing is newer', () => {
		show(NEVER_CHECKED);
		checked({ latest_version: '1.4.0', last_check: 'Sift is up to date.' });

		expect(text()).toContain('Sift is up to date.');
	});

	it('leaves a newer version to the line that already says it, once', () => {
		show(NEVER_CHECKED);
		checked({
			latest_version: '1.5.0',
			update_available: true,
			last_check: 'Sift 1.5.0 is available.'
		});

		expect(text().split('Sift 1.5.0 is available.')).toHaveLength(2);
	});

	it('says what it says today before any check', () => {
		show(NEVER_CHECKED);

		expect(text()).not.toContain(UNREAD);
		expect(text()).not.toContain('up to date');
	});
});
