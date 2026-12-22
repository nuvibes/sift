// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Swaps page: its address, the sections a link can land on, and the words of its own. */

/** One address for an admin and a guest; its query opens one swap or one of its doors. */
export const SWAPS_HREF = '/swap';

/** The sections, by the anchor each heading carries. */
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

/** The screen of one swap. */
export function swapHref(sessionId: string): string {
	return `${SWAPS_HREF}?${new URLSearchParams({ session: sessionId })}`;
}

export const SWAPS_WORDS = {
	title: 'Swaps',
	/* The page's one sentence, by who reads it. */
	lede: "Send files to another person's Sift, or receive files from it, through one of your tunnels.",
	guestLede: 'Ask the admin to send files you can see here to your own Sift.',
	/* A guest's one thing to do first, and what happens next. */
	ask: {
		heading: 'Ask for a swap',
		how: 'Select files, or open a person, Site, tag, folder, Collection, Photo Set or song, then choose Ask for a swap from the menu.',
		next: 'After the admin approves your request, the token to join the swap with is shown on your request below.'
	},
	settings: 'Swap settings',
	/* The way back from one swap or one door. */
	swap: 'Swap',
	start: 'Start a swap',
	join: 'Join a swap',
	startExchange: 'Start an exchange',
	joinExchange: 'Join an exchange',
	again: 'Swap again'
} as const;
