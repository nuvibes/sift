import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const kept = vi.hoisted(() => ({
	seen: new Map<string, string>(),
	unreadable: false
}));
const openSettings = vi.hoisted(() => vi.fn());

vi.mock('$lib/shell/interface-state.svelte', () => ({
	seenFor: async (tip: string) => {
		if (kept.unreadable) throw new Error('no answer');
		return kept.seen.get(tip) ?? null;
	},
	markSeen: (tip: string, occasion: string) => kept.seen.set(tip, occasion)
}));
vi.mock('$lib/settings-ui/settings-view', () => ({ openSettings }));

import { session } from '$lib/shell/session.svelte';
import { updates } from '$lib/shell/updates.svelte';
import { notices } from '$lib/tips/notices.svelte';
import UpdateBanner from './UpdateBanner.svelte';

const CURRENT: NonNullable<typeof updates.state> = {
	current_version: '1.4.0',
	latest_version: '1.4.0',
	update_available: false,
	notes: '',
	installed_notes: 'Faster thumbnails.',
	release_page: '',
	last_checked: 0,
	last_check: null,
	dismissed: false
};

let mounted: Record<string, unknown> | undefined;

async function render(state: NonNullable<typeof updates.state>): Promise<void> {
	updates.state = state;
	updates.loaded = true;
	mounted = mount(UpdateBanner, { target: document.body }) as Record<string, unknown>;
	await vi.advanceTimersByTimeAsync(0);
	flushSync();
}

beforeEach(() => {
	vi.useFakeTimers();
	kept.seen.clear();
	kept.unreadable = false;
	openSettings.mockReset();
	vi.spyOn(session, 'isAdmin', 'get').mockReturnValue(true);
	vi.spyOn(updates, 'load').mockResolvedValue();
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = undefined;
	notices.withdraw('notice.new_version');
	notices.withdraw('notice.updated');
	updates.state = null;
	updates.loaded = false;
	vi.restoreAllMocks();
	vi.useRealTimers();
});

describe("See what's new", () => {
	it('opens the version on Settings > Updates for a newer Sift, and counts as closing it', async () => {
		const dismiss = vi.spyOn(updates, 'dismiss').mockResolvedValue();
		await render({ ...CURRENT, latest_version: '1.5.0', update_available: true });
		expect(notices.showing?.action).toBe("See what's new");

		notices.press('notice.new_version');

		expect(openSettings).toHaveBeenCalledExactlyOnceWith('updates', 'updates.version');
		expect(dismiss).toHaveBeenCalledOnce();
		expect(notices.showing).toBeNull();
	});

	it('opens the notes for a Sift that was updated, and does not say it again', async () => {
		kept.seen.set('notice.updated', '1.3.0');
		await render(CURRENT);
		expect(notices.showing?.action).toBe("See what's new");

		notices.press('notice.updated');

		expect(openSettings).toHaveBeenCalledExactlyOnceWith('updates', 'notes-heading');
		expect(kept.seen.get('notice.updated')).toBe('1.4.0');
		expect(notices.showing).toBeNull();
	});
});

it('says nothing and notes nothing while what was seen before cannot be read', async () => {
	kept.unreadable = true;
	await render(CURRENT);

	expect(notices.showing).toBeNull();
	expect(kept.seen.size).toBe(0);
});
