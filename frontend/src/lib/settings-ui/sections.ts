import type { IconName } from '$lib/design/icons';

export interface SettingsSection {
	id: string;
	label: string;
	icon: IconName;
	admin?: boolean;
	layout?: 'table';
	desk?: true;
	phoneLabel?: string;
}

interface SettingsGroup {
	heading: string;
	sections: SettingsSection[];
}

export const SETTINGS_GROUPS: SettingsGroup[] = [
	{
		heading: 'Library',
		sections: [
			{ id: 'library', label: 'Folders', icon: 'folder', admin: true },
			{
				id: 'tasks',
				label: 'Tasks and Activity',
				icon: 'calendar_clock',
				admin: true,
				layout: 'table'
			},
			{ id: 'sites', label: 'Sites and Tunnels', icon: 'public', admin: true },
			{
				id: 'downloads',
				label: 'Downloads',
				phoneLabel: 'Download settings',
				icon: 'download',
				admin: true
			},
			{ id: 'swaps', label: 'Swaps', icon: 'swap_horiz', admin: true },
			{ id: 'editing', label: 'Editing', icon: 'content_cut', admin: true },
			{ id: 'playback', label: 'Playback', icon: 'video_settings' }
		]
	},
	{
		heading: 'Personal',
		sections: [
			{ id: 'profile', label: 'Profile', icon: 'account_circle' },
			{ id: 'appearance', label: 'Appearance', icon: 'palette' },
			{ id: 'get-to-know', label: 'Get to know Sift', icon: 'checklist' },
			{ id: 'insights', label: 'Insights', icon: 'insights' },
			{ id: 'privacy', label: 'Privacy and Security', icon: 'shield_person' },
			{ id: 'users', label: 'User Management', icon: 'supervised_user_circle', admin: true },
			{ id: 'shortcuts', label: 'Shortcuts', icon: 'keyboard', desk: true }
		]
	},
	{
		heading: 'Recognition',
		sections: [
			{ id: 'faces', label: 'Faces', icon: 'person', admin: true },
			{
				id: 'semantic',
				label: 'Smart Search',
				icon: 'auto_awesome',
				admin: true
			},
			{ id: 'stash-boxes', label: 'Stash-boxes', icon: 'language', admin: true },
			{ id: 'music', label: 'Music', icon: 'music_note_2', admin: true },
			{
				id: 'watermarks',
				label: 'Watermarks',
				icon: 'position_bottom_right',
				admin: true
			}
		]
	},
	{
		heading: 'System',
		sections: [
			{ id: 'general', label: 'General', icon: 'apps' },
			{ id: 'performance', label: 'Performance', icon: 'readiness_score', admin: true },
			{ id: 'maintenance', label: 'Maintenance', icon: 'mop', admin: true },
			{ id: 'backup', label: 'Backup and restore', icon: 'settings_backup_restore', admin: true },
			{ id: 'updates', label: 'Updates and Info', icon: 'upgrade' },
			{ id: 'documentation', label: 'Documentation', icon: 'menu_book' }
		]
	}
];

interface SettingsAddress {
	section: string;
	show?: string;
	key?: string;
	find?: string;
}

const MOVED_TO: Readonly<Record<string, Omit<SettingsAddress, 'key'>>> = {
	connections: { section: 'sites' },
	platforms: { section: 'sites' },
	compression: { section: 'editing' },
	accounts: { section: 'users' },
	theater: { section: 'playback' },
	schedule: { section: 'tasks' },
	jobs: { section: 'tasks', show: 'now' },
	importing: { section: 'tasks' },
	ledger: { section: 'tasks', show: 'history' },
	logs: { section: 'tasks', show: 'log' },
	about: { section: 'updates' }
};

const KEY_MOVED_TO: Readonly<Record<string, SettingsAddress & { key: string }>> = {
	'appearance.links_open_in': { section: 'general', key: 'general.links_open_in' },
	'edit.animation_format': { section: 'editing', key: 'edit.gif_format' },
	'appearance.closing_the_window': { section: 'general', key: 'general.closing_the_window' },
	'download.verbose': { section: 'tasks', show: 'log', key: 'download.verbose' },
	'performance.scan_history': { section: 'tasks', show: 'history', key: 'activity.runs' },
	'downloads.supported': { section: 'sites', key: 'sites.supported' },
	'swap.default_tunnel': { section: 'swaps', key: 'swaps.default_tunnel' },
	'swap.guest_tunnel': { section: 'swaps', key: 'swaps.default_tunnel' },
	'swaps.join_tunnel': { section: 'swaps', key: 'swaps.default_tunnel' },
	'sites.swap_join': { section: 'swaps', key: 'swaps.default_tunnel' },
	'sites.swap_tunnels': { section: 'swaps', key: 'swaps.tunnels' },
	'downloads.tools': { section: 'updates', key: 'updates.download_tools' },
	'downloads.tools.yt-dlp': { section: 'updates', key: 'updates.download_tools.yt-dlp' },
	'faces.nightly_from': { section: 'tasks', key: 'tasks.quiet_from' },
	'faces.nightly_until': { section: 'tasks', key: 'tasks.quiet_until' },
	'importing.scan': { section: 'tasks', key: 'tasks.scan.when' },
	'importing.generate': { section: 'tasks', key: 'tasks.generate.when' },
	'performance.scan_faces_on_import': { section: 'tasks', key: 'tasks.faces.when' },
	'semantic.describe_on_import': { section: 'tasks', key: 'tasks.smart-search.when' },
	'watermarks.read_on_import': { section: 'tasks', key: 'tasks.watermarks.when' },
	'music.fingerprint': { section: 'tasks', key: 'tasks.music.when' },
	'dedup.scan': { section: 'tasks', key: 'tasks.duplicates.when' },
	'suggestions.scan': { section: 'tasks', key: 'tasks.suggestions.when' },
	'stash_boxes.ask_new_files': { section: 'tasks', key: 'tasks.enrichment.when' },
	'tasks.update-check.when': { section: 'updates', key: 'updates.check_for_new_versions' },
	'importing.folders': { section: 'library', key: 'importing.folders' },
	'performance.generation_limit': { section: 'performance', key: 'performance.generation_limit' },
	'performance.scan_limit': { section: 'performance', key: 'performance.scan_limit' },
	'performance.share_reads_at_once': {
		section: 'performance',
		key: 'performance.share_reads_at_once'
	},
	'importing.at-once': { section: 'performance', key: 'performance.concurrency' },
	'importing.limits': { section: 'performance', key: 'performance.concurrency' },
	'importing.quiet-hours': { section: 'schedule', key: 'tasks.quiet-hours' },
	'performance.generate_fingerprints': {
		section: 'tasks',
		key: 'performance.generate_fingerprints'
	},
	'quarantine.keep_days': { section: 'maintenance', key: 'quarantine.keep_days' },
	'tasks.quarantine-prune.when': { section: 'maintenance', key: 'maintenance.quarantine' },
	'tasks.search-records-prune.when': { section: 'privacy', key: 'search.keep_records_days' },
	'tasks.unplayed-copies.when': { section: 'tasks', key: 'performance.repair_playback' },
	'tasks.face-subscriptions.when': { section: 'faces', key: 'faces.subscribe' },
	'tasks.messages-prune.when': { section: 'tasks', key: 'tasks.quiet-hours' },
	'tasks.selections-prune.when': { section: 'tasks', key: 'tasks.quiet-hours' },
	'importing.identify': { section: 'schedule', key: 'tasks.identify.when' },
	'importing.scan-now': { section: 'tasks', key: 'tasks.scan.when' },
	'importing.generate-now': { section: 'tasks', key: 'tasks.generate.when' },
	'importing.identify-now': { section: 'tasks', key: 'tasks.identify.when' },
	'importing.scan-stage': { section: 'tasks', key: 'tasks.scan.when' },
	'importing.generate-stage': { section: 'tasks', key: 'tasks.generate.when' },
	'importing.identify-stage': { section: 'tasks', key: 'tasks.identify.when' },
	'performance.repair_playback': { section: 'tasks', key: 'performance.repair_playback' },
	'faces.machine_budget': { section: 'performance', key: 'faces.machine_budget' },
	'faces.core_share': { section: 'performance', key: 'faces.core_share' },
	'faces.thread_count': { section: 'performance', key: 'faces.thread_count' },
	'editing.delete.ask': { section: 'general', key: 'editing.delete.ask' },
	'editing.remove.ask': { section: 'general', key: 'editing.remove.ask' },
	'privacy.network_sharing': { section: 'privacy', key: 'privacy.network_sharing' },
	'guests.can_change_sign_in': { section: 'users', key: 'guests.can_change_sign_in' },
	'guests.can_save_to_device': { section: 'users', key: 'guests.can_save_to_device' },
	'privacy.saved': { section: 'users', key: 'users.saved' },
	'privacy.search_history': { section: 'privacy', key: 'search.keep_records_days' },
	'music.lookup': { section: 'music', key: 'music.lookup' },
	'music.lookup_route': { section: 'music', key: 'music.lookup_route' },
	'stash-boxes.music': { section: 'music', key: 'music.acoustid' },
	'stash-boxes.music-key': { section: 'music', key: 'music.acoustid-key' },
	'stash-boxes.music-owed': { section: 'tasks', key: 'tasks.music-lookup.when' },
	'music.acoustid-owed': { section: 'tasks', key: 'tasks.music-lookup.when' },
	'stash-boxes.music-test': { section: 'music', key: 'music.acoustid-test' },
	'privacy.swaps': { section: 'swaps', key: 'swaps.device_id' },
	'updates.device_id': { section: 'swaps', key: 'swaps.device_id' },
	'updates.swaps': { section: 'swaps', key: 'swaps.device' },
	'updates.swap_partners': { section: 'swaps', key: 'swaps.partners' },
	'tasks.backup.when': { section: 'backup', key: 'tasks.backup.when' },
	'backup.every_days': { section: 'backup', key: 'backup.every_days' },
	'backup.at': { section: 'backup', key: 'backup.at' },
	'backup.switcher': { section: 'general', key: 'general.libraries' },
	'backup.new': { section: 'general', key: 'general.new_library' },
	'backup.duplicate': { section: 'general', key: 'general.duplicate' },
	'faces.enabled': { section: 'faces', key: 'faces.enabled' },
	'semantic.enabled': { section: 'semantic', key: 'semantic.enabled' },
	'watermarks.enabled': { section: 'watermarks', key: 'watermarks.enabled' },
	'about.sift': { section: 'updates', key: 'updates.version' },
	'updates.about': { section: 'updates', key: 'updates.version' }
};

export function resolveAddress(section: string, key?: string, show?: string): SettingsAddress {
	const row = key === undefined ? undefined : KEY_MOVED_TO[key];
	if (row) {
		const home = MOVED_TO[row.section];
		const landed: SettingsAddress = { section: home?.section ?? row.section, key: row.key };
		const tab = row.show ?? home?.show;
		if (tab !== undefined) landed.show = tab;
		return landed;
	}
	const moved = MOVED_TO[section];
	const landed: SettingsAddress = { section: moved?.section ?? section };
	const tab = show ?? moved?.show;
	if (tab !== undefined) landed.show = tab;
	if (key !== undefined) landed.key = key;
	return landed;
}

export function settingsPath(address: SettingsAddress): string {
	const asked = (['show', 'find'] as const).flatMap((name) => {
		const value = address[name];
		return value ? [`${name}=${encodeURIComponent(value)}`] : [];
	});
	const query = asked.length > 0 ? `?${asked.join('&')}` : '';
	const row = address.key ? `#${address.key}` : '';
	return `/settings/${address.section}${query}${row}`;
}

export const REGISTRY_HOME: Readonly<Record<string, string>> = {
	Library: 'library',
	Importing: 'importing',
	Editing: 'editing',
	Downloads: 'downloads',
	'Sites and Tunnels': 'sites',
	Playback: 'playback',
	Theater: 'playback',
	Identify: 'faces',
	'Smart Search': 'semantic',
	Watermarks: 'watermarks',
	'Stash-boxes': 'stash-boxes',
	Music: 'music',
	Performance: 'performance',
	'Scheduled tasks': 'tasks',
	Maintenance: 'maintenance',
	Logs: 'logs',
	'Privacy and Security': 'privacy',
	'User Management': 'users',
	Insights: 'insights',
	Appearance: 'appearance',
	Backup: 'backup',
	Updates: 'updates',
	About: 'about'
};

export const SETTINGS_SECTIONS: SettingsSection[] = SETTINGS_GROUPS.flatMap(
	(group) => group.sections
);

export const DEFAULT_SECTION = SETTINGS_SECTIONS[0].id;

export function firstSectionFor(admin: boolean): string {
	return SETTINGS_SECTIONS.find((one) => admin || !one.admin)?.id ?? DEFAULT_SECTION;
}

export function isKnownSection(id: string): boolean {
	return SETTINGS_SECTIONS.some((section) => section.id === id) || id in MOVED_TO;
}

export function settledSection(id: string): string {
	return resolveAddress(id).section;
}

export function sectionFor(id: string): SettingsSection | undefined {
	const settled = settledSection(id);
	return SETTINGS_SECTIONS.find((section) => section.id === settled);
}

export function labelFor(id: string): string {
	return sectionFor(id)?.label ?? 'Settings';
}
