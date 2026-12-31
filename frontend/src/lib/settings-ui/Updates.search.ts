// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Updates pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	/* Only an admin checks for updates, so a guest's sentence leaves that out. */
	lede: "See which version of Sift you're using, check for updates and read the license.",
	ledeGuest: "See which version of Sift you're using, and read the license.",
	thisCopy: 'This copy of Sift is',
	elsewhere: 'The library you are looking at is on another device, running',
	onlyHere:
		'Updating here only updates this device. You can update the other one on the computer running Sift.',
	running: 'You are running',
	fromSource: 'from source',
	available: (version: string) => `Sift ${version} is available.`,
	availableHere: (version: string) => `Sift ${version} is available for this copy.`,
	unchecked: "Sift couldn't check for updates. Everything else still works.",
	lastChecked: (when: string) => `Last checked ${when}.`,
	/* The one switch over the update check, and its press. */
	checking: {
		label: 'Check for new versions automatically',
		on: "Get a notification when a new version is available. This doesn't send anything about you.",
		off: 'Automatic checks are off. Click Check now to check for updates.',
		now: 'Check now'
	},
	notes: "What's new",
	install: {
		name: 'How to update',
		help: 'Download and install a new version of Sift.'
	},
	app: "Sift downloads and verifies the new version, then opens the installer. This doesn't change your files, Tags, ratings or Collections.",
	downloading: 'Downloading\u2026',
	downloadInstall: (version: string) => `Download and install Sift ${version}`,
	windowsWarns: {
		before:
			"Windows may warn you that it doesn't recognize the installer, because Sift doesn't have a paid code signing certificate. Click",
		moreInfo: 'More info',
		and: 'and then',
		runAnyway: 'Run anyway',
		after: '. Sift verifies the download with its own signature before it opens the installer.'
	},
	elsewhereInstall:
		"Install the new version in the Sift app on the computer running Sift. This doesn't change your files, Tags, ratings or Collections.",
	/* Installing on the computer running Sift, from another computer, where the Sift app there
	   answers through the server. */
	there: {
		says: (machine: string | null) =>
			`Sift downloads and verifies the new version on ${machine ?? 'the computer running Sift'}, installs it and restarts. This doesn't change your files, Tags, ratings or Collections.`,
		action: (version: string, machine: string | null) =>
			`Install Sift ${version} on ${machine ?? 'the computer running Sift'}`,
		checking: 'Downloading and verifying\u2026',
		/* The confirm before it starts: what happens, and what is lost meanwhile. */
		confirm: {
			title: (version: string, machine: string | null) =>
				`Install Sift ${version} on ${machine ?? 'the computer running Sift'}?`,
			consequence: (machine: string | null) =>
				`Sift closes on ${machine ?? 'the computer running Sift'}, updates and starts again. You can't use your library for a few minutes.`,
			confirm: 'Install'
		},
		updating: (machine: string | null) =>
			`Updating Sift on ${machine ?? 'the computer running Sift'}. This page reloads when it's done.`,
		slow: 'Sift is still updating. Open Sift on the computer running it, then reload this page.'
	},
	releasePage: 'Read about this release',
	hide: 'Dismiss for this version',
	hidden: 'You dismissed this notification. You can show it again below.',
	unavailable: "Sift couldn't load the update information. Reload the page to try again.",
	/** The block holding the notice somebody hid, while there is one to bring back. */
	notice: 'Update notice',
	/* Said when a search or a link names the hidden notice's row while nothing is hidden. */
	nothingHidden: "You haven't dismissed any update notifications.",
	hiddenRow: {
		label: 'Dismissed update notification',
		help: (version: string) => `Show the notification for version ${version} again.`,
		button: 'Unhide'
	},
	refusals: {
		unreachable: "Sift couldn't connect to the release page. Check your connection and try again.",
		incomplete: "The installer for that release isn't available yet. Try again later.",
		unverified:
			"Sift couldn't verify that release, so it didn't install it. Try again. If this happens twice, don't install it yourself.",
		none: 'You already have this version or a newer one.',
		failed: "Sift downloaded the installer but couldn't open it. Try again.",
		busy: 'An update is already in progress.'
	},
	opening: 'The installer is opening. Follow its steps to finish updating.',
	/* The version, for whoever the check's answer is not drawn for, while it is being read. */
	readingVersion: 'Checking\u2026',
	license: {
		heading: 'License and source code',
		help: 'Sift is free, open source software. You can use, study, change and share it.',
		label: 'License',
		name: 'GNU AGPL-3.0-or-later',
		source: 'Source code',
		notices: 'Third-party notices',
		noticesHelp:
			'The tools Sift comes with, and the code it builds on, each under its own license.',
		noticesLink: 'The licenses of the tools and code Sift includes.'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: 'Version',
		key: 'updates.version',
		section: 'updates',
		help: 'See which version of Sift is running.',
		keywords: 'about sift version build number release running installed'
	},
	{
		name: COPY.license.heading,
		key: 'updates.license',
		section: 'updates',
		help: COPY.license.help,
		keywords: 'licence license agpl gpl free software open source code github notices terms'
	},
	{
		name: COPY.checking.label,
		key: 'updates.check_for_new_versions',
		section: 'updates',
		admin: true,
		help: COPY.checking.on,
		keywords: 'update check automatic internet outbound request offline silent version release'
	},
	{
		name: COPY.install.name,
		section: 'updates',
		admin: true,
		help: COPY.install.help,
		keywords: 'update upgrade new version install installer release download latest'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: "What's new",
		key: 'notes-heading',
		section: 'updates',
		admin: true,
		keywords: 'whats new release notes changelog changes'
	},
	{
		name: COPY.notice,
		key: 'updates.notice',
		section: 'updates',
		admin: true,
		keywords: 'update notice tell me new version'
	},
	{
		name: COPY.license.label,
		section: 'updates',
		keywords: 'license agpl open source terms'
	},
	{
		name: COPY.license.source,
		section: 'updates',
		keywords: 'source code github repository'
	},
	{
		name: COPY.license.notices,
		section: 'updates',
		keywords: 'third party notices licenses dependencies credits'
	}
];
