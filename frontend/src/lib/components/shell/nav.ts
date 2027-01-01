import type { Verb } from '$lib/components/common/verbs';
import type { IconName } from '$lib/design/icons';
import { DESK_WIDTH } from '$lib/components/common/phone-width.svelte';

export interface NavItem {
	id: string;
	href: string;
	label: string;
	icon: IconName;
	admin?: boolean;
	panel?: boolean;
	fixed?: boolean;
	verbs?: (facts: RailFacts) => readonly Verb[];
}

type PhoneHome = 'tab' | 'library' | 'more' | 'cut';

interface RailItem extends NavItem {
	phone: PhoneHome;
}

interface RailFacts {
	readonly downloadStatus: 'error' | 'success' | 'none';
	clearDownloadStatus(): void;
}

function downloadsVerbs(facts: RailFacts): readonly Verb[] {
	const nothingNew = facts.downloadStatus === 'none';
	return [
		{
			id: 'mark-downloads-seen',
			label: 'Mark downloads as seen',
			icon: 'done_all',
			disabled: nothingNew,
			why: 'Nothing new',
			run: () => facts.clearDownloadStatus()
		}
	];
}

export const THEATER_MIN_WIDTH = DESK_WIDTH;

export const THEATER_ON_A_PHONE: boolean = false;

export const THEATER_DESK_HREF = '/theater?mode=desk';

export function theaterTabHref(onAPhone: boolean): string {
	return onAPhone ? '/theater' : '/remote';
}

export function remoteGoesTo(onAPhone: boolean): string | null {
	return onAPhone ? THEATER_DESK_HREF : null;
}

export const RAIL_DIVIDER = '--';

export const RAIL_NAV: RailItem[] = [
	{ id: 'browse', href: '/browse', label: 'Browse', icon: 'browse', phone: 'tab' },
	{ id: 'people', href: '/people', label: 'People', icon: 'person', phone: 'library' },
	{ id: 'sites', href: '/sites', label: 'Sites', icon: 'public', phone: 'library' },
	{ id: 'collections', href: '/collections', label: 'Collections', icon: 'box', phone: 'library' },
	{
		id: 'photo-sets',
		href: '/photo-sets',
		label: 'Photo Sets',
		icon: 'photo_library',
		phone: 'library'
	},
	{ id: 'tags', href: '/tags', label: 'Tags', icon: 'shoppingmode', phone: 'library' },
	{ id: 'songs', href: '/songs', label: 'Music', icon: 'music_note_2', phone: 'library' },
	{ id: 'loops', href: '/loops', label: 'Loops', icon: 'all_inclusive', phone: 'library' },
	{ id: 'favorites', href: '/favorites', label: 'Favorites', icon: 'favorite', phone: 'library' },
	{
		id: 'theater',
		href: '/theater',
		label: 'Theater',
		icon: 'interactive_space',
		phone: THEATER_ON_A_PHONE ? 'tab' : 'cut'
	},
	{
		id: 'organize',
		href: '/organize',
		label: 'Organize',
		icon: 'inbox',
		admin: true,
		phone: 'library'
	},
	{
		id: 'downloads',
		href: '/downloads',
		label: 'Downloads',
		icon: 'download',
		admin: true,
		verbs: downloadsVerbs,
		phone: 'tab'
	},
	{ id: 'swaps', href: '/swap', label: 'Swaps', icon: 'swap_horiz', phone: 'library' },
	{ id: 'hidden', href: '/hidden', label: 'Hidden', icon: 'visibility_off', phone: 'library' },
	{ id: 'insights', href: '/insights', label: 'Insights', icon: 'insights', phone: 'library' },
	{
		id: 'settings',
		href: '/settings',
		label: 'Settings',
		icon: 'settings',
		panel: true,
		fixed: true,
		phone: 'more'
	},
	{ id: 'recent', href: '/recent', label: 'Recently viewed', icon: 'history', phone: 'library' }
];

export const DEFAULT_RAIL_ORDER: string[] = [
	'browse',
	'people',
	'sites',
	'collections',
	'photo-sets',
	'tags',
	'songs',
	'loops',
	'favorites',
	'theater',
	RAIL_DIVIDER,
	'organize',
	'downloads',
	'swaps',
	'hidden',
	'insights',
	'settings',
	'recent'
];

export function navItem(id: string): NavItem | undefined {
	return RAIL_NAV.find((item) => item.id === id);
}

function declared(id: string): RailItem {
	const item = RAIL_NAV.find((one) => one.id === id);
	if (!item) throw new Error(`nav: no destination is declared as '${id}'`);
	return item;
}

export function libraryRows(order: readonly string[]): RailItem[] {
	return order
		.filter((id) => id !== RAIL_DIVIDER && id !== 'recent')
		.map(declared)
		.filter((item) => item.phone === 'library');
}

export const LIBRARY_ROWS: RailItem[] = [declared('recent'), ...libraryRows(DEFAULT_RAIL_ORDER)];

interface MobileTab extends NavItem {
	covers?: readonly string[];
}

const REMOTE_TAB: MobileTab = {
	id: 'remote',
	href: '/remote',
	label: 'Remote',
	icon: 'settings_remote'
};

export function thirdTab(onAPhone: boolean): MobileTab {
	return onAPhone
		? { ...declared('theater'), href: theaterTabHref(true), covers: ['/theater', '/remote'] }
		: REMOTE_TAB;
}

export const MOBILE_TABS: MobileTab[] = [
	declared('browse'),
	{
		id: 'library',
		href: '/library',
		label: 'Library',
		icon: 'newsstand',
		covers: RAIL_NAV.filter((item) => item.phone === 'library').map((item) => item.href)
	},
	thirdTab(THEATER_ON_A_PHONE),
	declared('downloads'),
	{
		id: 'more',
		href: '/more',
		label: 'More',
		icon: 'more_vert',
		covers: ['/settings']
	}
];

export function isTabActive(tab: MobileTab, pathname: string): boolean {
	return [tab.href, ...(tab.covers ?? [])].some((href) => isActive(href, pathname));
}

export function isActive(href: string, pathname: string): boolean {
	return pathname === href || pathname.startsWith(href + '/');
}
