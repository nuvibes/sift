import { goto, pushState, replaceState } from '$app/navigation';
import { page } from '$app/state';
import { PHONE_WIDTH } from '$lib/components/common/phone-width.svelte';
import { MOBILE_TABS } from '$lib/components/shell/nav';
import { revealSetting } from '$lib/settings-ui/settings-anchor.svelte';
import { session } from '$lib/shell/session.svelte';
import { firstSectionFor, resolveAddress, settingsPath } from '$lib/settings-ui/sections';

export const SETTINGS_LIST_ON_A_PHONE: { href: string; label: string } = (() => {
	const more = MOBILE_TABS.find((tab) => tab.id === 'more');
	if (!more) throw new Error('settings-view: the phone bar has no More tab');
	return { href: more.href, label: more.label };
})();

function onAPhone(): boolean {
	return typeof matchMedia === 'function' && matchMedia(PHONE_WIDTH).matches;
}

interface SettingsModalState {
	settings: string;
	direct?: boolean;
}

export function openSettings(section: string, key?: string, show?: string, find?: string): void {
	const to = { ...resolveAddress(section, key, show), find };
	pushState(settingsPath(to), {
		settings: to.section
	} satisfies SettingsModalState);
	if (to.key) void revealSetting(to.key, to.section);
}

export function showSettingsSection(section: string, key?: string, show?: string): void {
	const to = resolveAddress(section, key, show);
	replaceState(settingsPath(to), {
		settings: to.section,
		direct: page.state.direct
	} satisfies SettingsModalState);
	if (to.key) void revealSetting(to.key, to.section);
}

export function enterSettings(section: string, key?: string, show?: string): void {
	if (onAPhone() && page.url.pathname === '/settings' && key === undefined && show === undefined) {
		void goto(SETTINGS_LIST_ON_A_PHONE.href, { replace: true });
		return;
	}
	const to = resolveAddress(section, key, show);
	const moved = to.section !== section || to.key !== key || to.show !== show;
	replaceState(moved ? settingsPath(to) : window.location.href, {
		settings: to.section,
		direct: true
	} satisfies SettingsModalState);
	if (to.key) void revealSetting(to.key, to.section);
}

export function opensHere(event: MouseEvent): boolean {
	if (event.defaultPrevented || event.button !== 0) return false;
	return !(event.metaKey || event.ctrlKey || event.shiftKey || event.altKey);
}

export function openSettingsInstead(
	event: MouseEvent,
	section = firstSectionFor(session.isAdmin),
	key?: string,
	show?: string,
	find?: string
): void {
	if (!opensHere(event)) return;
	event.preventDefault();
	openSettings(section, key, show, find);
}
