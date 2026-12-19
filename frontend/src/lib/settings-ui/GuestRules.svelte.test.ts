/* User Management > What guests can do: both guest rules and the door to the saved copies, reached
 * by every address they had on Privacy and Security. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { readFileSync } from 'node:fs';
import GuestRules from './GuestRules.svelte';
import { resolveAddress } from './sections';

const save = vi.hoisted(() => vi.fn(async () => true));
const show = vi.hoisted(() => vi.fn());

vi.mock('./panel.svelte', () => ({
	SettingsPanel: class {
		async load() {}
		entry(key: string) {
			return { key, value: false, default: false, label: key, help: '' };
		}
		value() {
			return false;
		}
		save = save;
	}
}));
vi.mock('$lib/settings-ui/settings-view', () => ({ showSettingsSection: show }));

let host: HTMLDivElement;
let shown: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
	shown = mount(GuestRules, { target: host });
	flushSync();
});

afterEach(() => {
	if (shown) unmount(shown);
	host.remove();
	vi.clearAllMocks();
});

it('draws both guest rules and the saved copies in one group, and saves a rule here', () => {
	const group = host.querySelector('[id="users.guest_rules"]')?.closest('section') ?? host;
	for (const id of ['guests.can_change_sign_in', 'guests.can_save_to_device', 'users.saved'])
		expect(group.querySelector(`[id="${id}"]`), id).not.toBeNull();
	(group.querySelector('[id="guests.can_save_to_device"] [role="switch"]') as HTMLElement).click();
	flushSync();
	expect(save).toHaveBeenCalledWith('guests.can_save_to_device', true);
});

it('opens App History at the saved copies', () => {
	const press = host.querySelector('[id="users.saved"] button') as HTMLElement;
	press.click();
	expect(show).toHaveBeenCalledWith('tasks', 'activity.saved');
});

it('is reached at its home on User Management by every address it had on Privacy', () => {
	for (const key of ['guests.can_change_sign_in', 'guests.can_save_to_device'])
		expect(resolveAddress('privacy', key)).toEqual({ section: 'users', key });
	expect(resolveAddress('privacy', 'privacy.saved')).toEqual({
		section: 'users',
		key: 'users.saved'
	});
	// User Management is an admin's section: the rules are never drawn for a guest.
	const users = readFileSync('src/lib/settings-ui/Users.svelte', 'utf8');
	expect(users).toContain('<GuestRules />');
});
