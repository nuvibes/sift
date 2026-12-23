import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { api } from '$lib/api/client';
import { updates, type UpdateState } from '$lib/shell/updates.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import Updates from './Updates.svelte';
import { COPY } from './Updates.search';

/* Updating the computer running Sift from another one: only an admin is offered it, only where
 * this window cannot install, and the wait ends either back on the new run or with a sentence. */

const viewer = vi.hoisted(() => ({ isAdmin: true }));
vi.mock('$lib/shell/session.svelte', () => ({ session: viewer }));
const followSwitch = vi.hoisted(() => vi.fn(async () => true));
vi.mock('./follow-switch', () => ({ followSwitch }));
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

const AVAILABLE: UpdateState = {
	current_version: '1.4.0',
	latest_version: '1.5.0',
	update_available: true,
	notes: '',
	installed_notes: '',
	release_page: '',
	last_checked: 0,
	dismissed: false,
	last_check: 'Sift 1.5.0 is available.'
};

let host: HTMLElement;

function showThere(answer: { ok: boolean; version: string | null; reason: string | null }) {
	const post = vi.spyOn(api, 'post').mockResolvedValue(answer as never);
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/update/version') return { version: '1.4.0' } as never;
		if (path === '/desktop') {
			return {
				has_app: true,
				machine: 'DESK-ONE',
				starts_with_windows: null,
				sharing: null
			} as never;
		}
		throw new Error('offline');
	});
	vi.spyOn(updates, 'load').mockImplementation(async () => {
		updates.state = AVAILABLE;
		updates.loaded = true;
	});
	host = document.createElement('div');
	document.body.append(host);
	mount(Updates, { target: host });
	flushSync();
	return post;
}

async function settle() {
	for (let turn = 0; turn < 12; turn += 1) await Promise.resolve();
	flushSync();
}

const installThere = () =>
	[...host.querySelectorAll('button')].find((b) =>
		b.textContent?.includes(COPY.there.action('1.5.0', 'DESK-ONE'))
	);

async function pressAndConfirm() {
	await settle();
	installThere()?.click();
	await settle();
	[...document.body.querySelectorAll('button')]
		.find((b) => b.textContent?.trim() === COPY.there.confirm.confirm)
		?.click();
	await settle();
}

beforeEach(() => {
	viewer.isAdmin = true;
	updates.state = null;
	updates.loaded = false;
	updates.here = null;
	followSwitch.mockReset();
	followSwitch.mockResolvedValue(true);
});

afterEach(() => {
	vi.restoreAllMocks();
	delete window.sift;
	host?.remove();
	document.body.innerHTML = '';
});

describe('updating the computer running Sift', () => {
	it('asks first, in two sentences, saying the page goes away for a few minutes', async () => {
		const post = showThere({ ok: true, version: '1.5.0', reason: null });
		await settle();
		installThere()?.click();
		await settle();

		expect(post).not.toHaveBeenCalled();
		expect(document.body.textContent).toContain(COPY.there.confirm.consequence('DESK-ONE'));
		expect(COPY.there.confirm.consequence('DESK-ONE').split('. ')).toHaveLength(2);
	});

	it('waits for the new run of the server, and asks nothing of it', async () => {
		const post = showThere({ ok: true, version: '1.5.0', reason: null });
		await pressAndConfirm();

		expect(post).toHaveBeenCalledWith('/desktop/update');
		expect(followSwitch).toHaveBeenCalledOnce();
	});

	it('says so when the server has not come back in time', async () => {
		followSwitch.mockResolvedValue(false);
		const said = vi.spyOn(toasts, 'show');
		showThere({ ok: true, version: '1.5.0', reason: null });
		await pressAndConfirm();

		expect(said).toHaveBeenCalledWith(COPY.there.slow, { tone: 'error' });
		expect(text()).not.toContain(COPY.there.updating('DESK-ONE'));
	});

	it('says an update already under way, and waits for nothing', async () => {
		const said = vi.spyOn(toasts, 'show');
		showThere({ ok: false, version: null, reason: 'busy' });
		await pressAndConfirm();

		expect(said).toHaveBeenCalledWith(COPY.refusals.busy, { tone: 'error' });
		expect(followSwitch).not.toHaveBeenCalled();
	});

	it('is never offered to a guest', async () => {
		viewer.isAdmin = false;
		showThere({ ok: true, version: '1.5.0', reason: null });
		await settle();

		expect(installThere()).toBeUndefined();
	});

	it('is not offered where this window installs for itself', async () => {
		window.sift = { applyUpdate: vi.fn(async () => ({ ok: true })) } as never;
		showThere({ ok: true, version: '1.5.0', reason: null });
		await settle();

		expect(installThere()).toBeUndefined();
	});
});

function text(): string {
	return host.textContent ?? '';
}
