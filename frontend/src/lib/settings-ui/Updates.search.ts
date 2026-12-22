// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Updates pane's words, and what somebody can type to find them. */
import type { Searchable } from './search';

export const COPY = {
	/* Only an admin checks for updates, so a guest's sentence leaves that out. */
	lede: 'See which version of Sift you run, check for a newer one, and read the license.',
	ledeGuest: 'See which version of Sift you run, and read the license it comes under.',
	thisCopy: 'This copy of Sift is',
	elsewhere: 'The library you are looking at is on another device, running',
	onlyHere:
		"Updating here changes only this device. The library keeps its own version until it's updated on the computer running Sift.",
	running: 'You are running',
	fromSource: 'from source',
	available: (version: string) => `Sift ${version} is available.`,
	availableHere: (version: string) => `Sift ${version} is available for this copy.`,
	unchecked: "Sift hasn't been able to check for a newer version. Everything else works as normal.",
	lastChecked: (when: string) => `Last checked ${when}.`,
	/* The one switch over the update check, and its press. */
	checking: {
		label: 'Check for new versions automatically',
		on: 'You hear about a new version within a few hours. The check reads a public list and sends nothing about you or your library.',
		off: 'Sift checks only when you press Check now, and makes no other request to the internet.',
		now: 'Check now'
	},
	notes: "What's new",
	install: {
		name: 'How to update',
		help: 'Download and install a new version of Sift.'
	},
	app: 'Sift can download this for you. It checks that the download came from Sift before anything opens, and then the installer asks you to confirm. Your library is untouched, with nothing moved, renamed or deleted, and your tags, ratings and collections as they are.',
	downloading: 'Downloading\u2026',
	downloadInstall: (version: string) => `Download and install Sift ${version}`,
	windowsWarns: {
		before:
			"Windows may warn you that it doesn't recognize the file. That's expected, because the installer isn't signed with a paid certificate, and a new one has no reputation yet. Choose",
		moreInfo: 'More info',
		and: 'and then',
		runAnyway: 'Run anyway',
		after:
			'. Sift checks the download against its own signature first, which is what proves where it came from.'
	},
	elsewhereInstall:
		'Install it from the Sift app on the computer running Sift. Your library is untouched, with nothing moved, renamed or deleted.',
	/* Installing on the computer running Sift, from another computer, where the Sift app there
	   answers through the server. */
	there: {
		says: (machine: string | null) =>
			`Sift can update itself on ${machine ?? 'the computer running Sift'} for you. It checks that the download came from Sift, installs it there and starts again. Your library is untouched, with nothing moved, renamed or deleted.`,
		action: (version: string, machine: string | null) =>
			`Install Sift ${version} on ${machine ?? 'the computer running Sift'}`,
		checking: 'Downloading and checking\u2026',
		/* The confirm before it starts: what happens, and what is lost meanwhile. */
		confirm: {
			title: (version: string, machine: string | null) =>
				`Install Sift ${version} on ${machine ?? 'the computer running Sift'}?`,
			consequence: (machine: string | null) =>
				`Sift on ${machine ?? 'the computer running Sift'} closes, updates and starts again. This page can't reach your library for a few minutes while it does.`,
			confirm: 'Install'
		},
		updating: (machine: string | null) =>
			`Sift is updating on ${machine ?? 'the computer running Sift'}. This page comes back when it has started again.`,
		slow: "Sift hasn't come back yet. Open Sift on the computer running Sift and reload this page."
	},
	releasePage: 'Read about this release',
	hide: 'Hide this notice for this version',
	hidden: 'You hid this notice. Unhide it below.',
	unavailable: "This section isn't available.",
	/** The block holding the notice somebody hid, while there is one to bring back. */
	notice: 'Update notice',
	/* Said when a search or a link names the hidden notice's row while nothing is hidden. */
	nothingHidden: "No update notice is hidden, so there's nothing to unhide.",
	hiddenRow: {
		label: 'Hidden update notice',
		help: (version: string) =>
			`Unhide the notice you hid about version ${version} to read it again.`,
		button: 'Unhide'
	},
	refusals: {
		unreachable: "Sift couldn't reach the release page. Check your connection and try again.",
		incomplete: 'That release has no installer yet. Try again shortly.',
		unverified:
			"That release didn't match Sift's signature, so nothing was installed. Try again, and if it happens twice, don't install it by hand.",
		none: "That release isn't newer than this copy of Sift, so nothing was installed.",
		failed: "The installer downloaded but wouldn't open. Try again.",
		busy: 'An update is already under way, so wait for it to finish.'
	},
	opening: 'The installer is opening. Follow it and Sift restarts on the new version.',
	/* The version, for whoever the check's answer is not drawn for, while it is being read. */
	readingVersion: 'Checking\u2026',
	license: {
		heading: 'License and source code',
		help: 'Run, study, change and share Sift, free software that gives anyone you run it for the same freedoms.',
		label: 'License',
		name: 'GNU AGPL-3.0-or-later',
		source: 'Source code',
		notices: 'Third-party notices',
		noticesHelp:
			'The tools Sift comes with, and the code it builds on, each under its own license.',
		noticesLink: 'Read the notices'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: 'Version',
		key: 'updates.version',
		section: 'updates',
		help: 'Which version of Sift is running.',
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
