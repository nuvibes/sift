import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const seen = new Map<string, string>();
vi.mock('$lib/shell/interface-state.svelte', () => ({
	seenFor: async (tip: string) => seen.get(tip) ?? null,
	markSeen: (tip: string, occasion: string) => seen.set(tip, occasion)
}));

const openSettings = vi.fn();
vi.mock('$lib/settings-ui/settings-view', async (original) => ({
	...(await original<Record<string, unknown>>()),
	openSettings
}));

const { session } = await import('$lib/shell/session.svelte');
const { updates } = await import('$lib/shell/updates.svelte');
const { notices } = await import('$lib/tips/notices.svelte');
const { default: UpdateBanner } = await import('./UpdateBanner.svelte');
type UpdateState = NonNullable<typeof updates.state>;

/* What the update check says becomes a Notice, offered only when there is something to say, only
 * to somebody who can act on it, and never again once closed for that version. */

const AVAILABLE: UpdateState = {
	current_version: '1.4.0',
	latest_version: '1.5.0',
	update_available: true,
	notes: 'Faster thumbnails.',
	installed_notes: '',
	release_page: '',
	last_checked: 0,
	last_check: null,
	dismissed: false
};

let mounted: Record<string, unknown> | undefined;

async function render(state: UpdateState | null, { admin = true }: { admin?: boolean } = {}) {
	vi.spyOn(session, 'isAdmin', 'get').mockReturnValue(admin);
	vi.spyOn(updates, 'load').mockImplementation(async () => {});
	updates.state = state;
	updates.loaded = state !== null;
	const host = document.createElement('div');
	document.body.append(host);
	mounted = mount(UpdateBanner, { target: host }) as Record<string, unknown>;
	flushSync();
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

beforeEach(() => {
	seen.clear();
	openSettings.mockReset();
	notices.withdraw('notice.new_version');
	notices.withdraw('notice.updated');
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = undefined;
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

describe('a newer Sift', () => {
	it('is offered as a Notice naming the version, which leads to Settings > Updates', async () => {
		await render(AVAILABLE);
		expect(notices.showing?.id).toBe('notice.new_version');
		expect(notices.showing?.sentence).toContain('1.5.0');
	});

	it('closed, is dismissed for that version on the server too', async () => {
		await render(AVAILABLE);
		const dismiss = vi.spyOn(updates, 'dismiss').mockResolvedValue();
		notices.close('notice.new_version');
		expect(dismiss).toHaveBeenCalledOnce();
		expect(seen.get('notice.new_version')).toBe('1.5.0');
	});

	it('is not offered when current or already dismissed', async () => {
		await render({ ...AVAILABLE, update_available: false, latest_version: '1.4.0' });
		expect(notices.showing).toBeNull();
		unmount(mounted!);
		await render({ ...AVAILABLE, dismissed: true });
		expect(notices.showing).toBeNull();
	});

	it('is not offered to a guest, who is not even asked', async () => {
		await render(AVAILABLE, { admin: false });
		expect(notices.showing).toBeNull();
		expect(updates.load).not.toHaveBeenCalled();
	});
});

describe('an update', () => {
	it('is only noted the first time an account sees a version, so a new library hears nothing', async () => {
		await render({ ...AVAILABLE, update_available: false, latest_version: '1.4.0' });
		expect(notices.showing).toBeNull();
		expect(seen.get('notice.updated')).toBe('1.4.0');
	});

	const UPDATED: UpdateState = {
		...AVAILABLE,
		update_available: false,
		latest_version: '1.4.0',
		notes: '',
		installed_notes: 'Sorts by date taken.',
		last_checked: 1_700_000_000
	};

	it('is said once a later version runs, and leads to the notes of that version', async () => {
		seen.set('notice.updated', '1.3.0');
		await render(UPDATED);
		expect(notices.showing?.id).toBe('notice.updated');
		expect(notices.showing?.sentence).toBe(
			'Sift was updated to 1.4.0, and its notes say what changed.'
		);
		notices.press('notice.updated');
		expect(openSettings).toHaveBeenCalledExactlyOnceWith('updates', 'notes-heading');
		expect(seen.get('notice.updated')).toBe('1.4.0');
	});

	it.each([
		['the check read no notes for it', { installed_notes: '', latest_version: null }],
		[
			'the pane shows the notes of a newer version',
			{ notes: 'Faster thumbnails.', installed_notes: '', dismissed: true, update_available: true }
		],
		[
			'there is no list of releases to check',
			{
				installed_notes: '',
				latest_version: null,
				last_checked: 0,
				last_check:
					"Sift has no list of releases to check, so it can't tell you about a newer version."
			}
		]
	])('promises no notes where %s', async (_why, state) => {
		seen.set('notice.updated', '1.3.0');
		await render({ ...UPDATED, ...state });
		expect(notices.showing?.sentence).toBe(
			'Sift was updated to 1.4.0, the version Updates and Info now shows.'
		);
		notices.press('notice.updated');
		expect(openSettings).toHaveBeenCalledExactlyOnceWith('updates', 'updates.version');
	});

	it('waits for the first check after a start, then says which it is', async () => {
		seen.set('notice.updated', '1.3.0');
		await render({ ...UPDATED, latest_version: null, installed_notes: '', last_checked: 0 });
		expect(notices.showing).toBeNull();
		expect(seen.get('notice.updated')).toBe('1.3.0');

		updates.state = UPDATED;
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
		expect(notices.showing?.sentence).toContain('its notes say what changed');
	});
});
