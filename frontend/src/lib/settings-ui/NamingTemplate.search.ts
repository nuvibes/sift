// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a downloaded file is named and where it lands: the words, and what somebody can type to
 * find them. */
import type { Searchable } from './search';
import { NO_DOWNLOAD_FOLDER } from '$lib/library/destinations.svelte';

/** Said beside the row and again in the sheet, before the press that does it. */
const OUTSIDE =
	'If you choose a folder outside your library, Sift adds the folder to your library and imports the files already inside.';

export const COPY = {
	heading: 'Folders and filenames',
	name: 'Filename template',
	help: 'Choose how Sift names downloads, and which folder they go in.',
	cannotLoad: "Sift couldn't load these settings. Reload the page to try again.",
	notSaved: "Sift couldn't save your change",
	notUndone: "Sift couldn't undo your change",
	folder: 'Download folder',
	folderHelp: 'Choose where downloads are saved to by default.',
	folderMore: OUTSIDE,
	choose: 'Choose a folder',
	/** The one folder sheet, as every chooser of a folder opens it. */
	picker: {
		title: 'Choose the download folder',
		help: OUTSIDE,
		use: 'Use this folder'
	},
	siteFolder: 'Download folder',
	defaultFolder: 'Download folder',
	/** The folder row with nothing set. Shared with every chooser that offers the default, so
	 *  Settings and the Downloads screen never describe the unset state differently. */
	notSet: NO_DOWNLOAD_FOLDER,
	perSite: {
		name: 'Per-Site settings',
		help: 'Use a different folder, filename template or downloader for one Site.'
	},
	noneYet: 'No Sites have their own settings yet.',
	addSite: 'Give a Site its own settings',
	/* A Site card's three answers each follow something different when the Site has none of its
	   own: the folder follows the row above, the name is the one Sift ships for that Site, and
	   the downloader is Sift's choice (the server's word for it, "Sift"). */
	/* Short enough for the row's control column, where a longer phrase would be cut short. */
	followFolder: 'Default',
	reset: "Remove this Site's settings",
	resetSite: (site: string) => `Remove the settings for ${site}`,
	afterReset: (site: string) =>
		`${site} will use your default download folder and filename template, and Sift chooses the downloader.`,
	folderFor: (site: string) => `Download folder for ${site}`,
	downloader: 'Downloader',
	downloaderFor: (site: string) => `Downloader for ${site}`,
	/** The box for the rule every address Sift has no Site for follows. */
	otherAddresses: "Filename template for Sites that aren't officially supported by Sift",
	otherAddressesHelp: "Choose how Sift names files from Sites that aren't in the list.",
	selectSite: 'Select a Site',
	field: {
		presets: 'Filename templates',
		presetsHelp: 'Choose a ready-made filename template.',
		presetsFor: (site: string) => `Filename templates for ${site}`,
		ownRule: 'Your own template',
		keep: 'The original filename',
		siftsName: "Sift's default template",
		/** The fold the words are kept under, counted. */
		tokensFold: (count: number) =>
			count === 1 ? 'Show the word you can add' : `Show the ${count} words you can add`,
		tokens: 'Choose a word to add it to the filename.',
		tokensFor: (site: string) =>
			`Choose a word to add it to the filename. All of these work with ${site}.`,
		/* Which of the three states a Site's row is in. */
		shippedRule: (site: string, rule: string) => `Sift names ${site} files ${rule} by default.`,
		shippedKeep: (site: string) => `Sift keeps the original filename from ${site} by default.`,
		chosenKeep: (site: string) => `Keeps the original filename from ${site}.`,
		typedRule: (rule: string) =>
			`You're using your own template. Clear the box to go back to the default, ${rule}.`,
		typedKeep: (site: string) =>
			`You're using your own template. Clear the box to keep the original filename from ${site}.`,
		wouldBe: 'Example filename',
		keeps: 'Files keep their original filename.'
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.folder,
		key: 'downloads.default_folder',
		section: 'downloads',
		help: COPY.folderHelp,
		keywords: 'download folder location where downloads go save destination directory choose path'
	},
	{
		name: COPY.name,
		key: 'downloads.name_template',
		section: 'downloads',
		help: COPY.help,
		keywords:
			'filename pattern rename folder subfolder organize organise per site title date download location'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.field.presets,
		section: 'downloads',
		keywords: 'name presets file name rule template ready made'
	},
	{
		name: COPY.heading,
		section: 'downloads',
		keywords: 'folders file names naming where downloads land'
	},
	{
		name: COPY.perSite.name,
		section: 'downloads',
		keywords: 'per site settings own folder naming method each site'
	},
	{
		name: COPY.downloader,
		section: 'downloads',
		keywords: 'downloader method tool service fetch'
	},
	{
		name: COPY.addSite,
		section: 'downloads',
		keywords: 'add site own settings per site override'
	}
];
