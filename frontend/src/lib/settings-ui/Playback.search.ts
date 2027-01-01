// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';

export const COPY = {
	lede: 'Choose how videos and photos play in the players and Theater.',
	cannotLoad: "Sift couldn't load these settings. Reload the page to try again.",
	theater: 'Theater',
	leftOff: 'Where you left off',
	converted: 'Transcoded videos',
	popout: 'Popout',
	screenshots: 'Screenshots',
	folderIsAdmins:
		'Only admins can save screenshots to a library folder. Sift downloads yours instead.',
	onThePlayer: (label: string) =>
		`Use \u201c${label}\u201d on the player to change this. Sift remembers what you chose last.`,
	leaveToMini: {
		name: 'Keep playing in the mini player',
		help: 'Keep videos playing in the mini player when you click a link that takes you out of the popout player.',
		more: 'If you turn this off, the video stops. Pressing Escape or clicking outside the popout always stops the video.'
	},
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
