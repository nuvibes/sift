// SPDX-License-Identifier: AGPL-3.0-or-later

export const SWAPS_HREF = '/swap';

export const SWAPS_SECTION = {
	requests: 'requests',
	running: 'running',
	devices: 'devices',
	past: 'past'
} as const;

type Section = (typeof SWAPS_SECTION)[keyof typeof SWAPS_SECTION];

export function sectionHref(section: Section): string {
	return `${SWAPS_HREF}#${section}`;
}

export const requestAnchor = (id: string): string => `request-${id}`;
export const requestHref = (id: string): string => `${SWAPS_HREF}#${requestAnchor(id)}`;

export function requestIn(fragment: string): string | null {
	return /^request-([0-9A-Za-z]+)$/.exec(fragment)?.[1] ?? null;
}

export function swapHref(sessionId: string): string {
	return `${SWAPS_HREF}?${new URLSearchParams({ session: sessionId })}`;
}

export const SWAPS_WORDS = {
	title: 'Swaps',
	lede: "Send files to or receive files from another person's Sift.",
	guestLede: 'Ask an admin to send files you can see here to your own Sift.',
	ask: {
		heading: 'Ask for a Swap',
		how: 'Select files, or open a Person, Site, Tag, folder, Collection, Photo Set or Song, then choose Ask for a Swap in the menu.',
		next: 'After an admin approves your request, use the token on it to join the Swap.'
	},
	settings: 'Swap settings',
	swap: 'Swap',
	start: 'Start a Swap',
	join: 'Join a Swap',
	startNote: 'Send files, receive files, or both.',
	joinNote: 'Join a Swap.',
	startExchange: 'Start an exchange',
	joinExchange: 'Join an exchange',
	again: 'Swap again'
} as const;
