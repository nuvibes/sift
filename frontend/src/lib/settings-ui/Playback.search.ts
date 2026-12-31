// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Playback pane's words, and what somebody can find on it that is not a registry setting. */
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose how videos and photos play in the players and Theater.',
	cannotLoad: "Sift couldn't load these settings. Reload the page to try again.",
	/* Theater's group. What a wall STARTS as; every cell can be changed on the wall itself. */
	theater: 'Theater',
	/** The first two groups: where a video is picked up again, and the copies made to play one. */
	leftOff: 'Where you left off',
	converted: 'Transcoded videos',
	popout: 'Popout',
	/* The drawer's Screenshot press. Both rows' words are the registry's; this is the group's. */
	screenshots: 'Screenshots',
	/* Why a search or a link lands on no row. The folder a saved screenshot goes to is an admin's
	   choice, because it adds a file to the library; the three the player keeps are set by using it. */
	folderIsAdmins:
		'Only admins can save screenshots to a library folder. Sift downloads yours instead.',
	onThePlayer: (label: string) =>
		`Use \u201c${label}\u201d on the player to change this. Sift remembers what you chose last.`,
	leaveToMini: {
		name: 'Keep playing in the mini player',
		help: 'Keep videos playing in the mini player when you click a link that takes you out of the popout player.',
		more: 'If you turn this off, the video stops. Pressing Escape or clicking outside the popout always stops the video.'
	},
	/* The phone as a remote. A fact about THIS browser, remembered in it, so it is not a registry
	   setting: the same person may want the laptop on the sofa driven and the desk's tab left alone. */
	remote: 'Remote',
	thisBrowser: {
		name: 'Let your phone control this browser',
		help: 'Control videos and Theater in this browser from your phone. You need to sign in as the same User on both.',
		more: 'Videos and Theater walls in this browser appear in Remote on your phone. This only applies to this browser.',
		helpApp:
			"You can always control the Sift app from your phone if you're signed in as the same User.",
		moreApp: 'The Sift app always appears in Remote on your phone.'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.leaveToMini.name,
		key: 'playback.popout.leave_to_mini',
		section: 'playback',
		help: COPY.leaveToMini.help,
		keywords: 'popout mini player picture in picture link navigate keep playing'
	},
	{
		name: COPY.thisBrowser.name,
		key: 'playback.remote.this_browser',
		section: 'playback',
		help: COPY.thisBrowser.help,
		keywords: 'remote phone control cast pair tab browser laptop'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.leftOff,
		section: 'playback',
		keywords: 'resume continue where you left off playthrough photos pictures'
	},
	{
		name: COPY.converted,
		section: 'playback',
		admin: true,
		keywords: 'converted transcode videos largest size space disk cache copies'
	},
	{
		name: COPY.popout,
		section: 'playback',
		keywords: 'popout window player mini'
	},
	{
		name: COPY.remote,
		section: 'playback',
		keywords: 'remote phone control cast'
	}
];
