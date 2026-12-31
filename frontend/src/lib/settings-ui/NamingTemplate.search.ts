// SPDX-License-Identifier: AGPL-3.0-or-later
/* What a downloaded file is named and where it lands: the words, and what somebody can type to
 * find them. */
import type { Searchable } from './search';
import { NO_DOWNLOAD_FOLDER } from '$lib/library/destinations.svelte';

/** Said beside the row and again in the sheet, before the press that does it. */
const OUTSIDE =
	'If you choose a folder outside your library, Sift adds the folder to your library and imports the files already inside.';

export const COPY = {
	heading: 'Folders and file names',
	name: 'Name template',
	help: 'Choose what a downloaded file is called, and which folder it goes in.',
	cannotLoad: "Couldn't load these settings. Reload the page to try again.",
	notSaved: "Your change couldn't be saved",
	notUndone: "Your change couldn't be undone",
	folder: 'Download folder',
	folderHelp: "Choose where downloads are saved when you don't choose another folder.",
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
		help: 'Choose a different folder, file name or downloader for one Site.'
	},
	noneYet: 'No Site has its own settings yet.',
	addSite: 'Give a Site its own settings',
	/* A Site card's three answers each follow something different when the Site has none of its
	   own: the folder follows the row above, the name is the one Sift ships for that Site, and
	   the downloader is Sift's choice (the server's word for it, "Sift"). */
	/* Short enough for the row's control column, where a longer phrase would be cut short. */
	followFolder: 'Default',
	reset: "Remove this Site's settings",
	resetSite: (site: string) => `Remove the settings for ${site}`,
	afterReset: (site: string) =>
		`Without settings of its own, ${site} uses the download folder above, Sift's default name and the downloader Sift chooses.`,
	folderFor: (site: string) => `Download folder for ${site}`,
	downloader: 'Downloader',
	downloaderFor: (site: string) => `Downloader for ${site}`,
	/** The box for the rule every address Sift has no Site for follows. */
	otherAddresses: 'Name template for other addresses',
	otherAddressesHelp:
		"Choose how Sift names files from links that don't belong to any Site in the list.",
	selectSite: 'Select a Site',
	field: {
		presets: 'Name presets',
		presetsHelp: 'Pick a ready-made rule to fill the box below.',
		presetsFor: (site: string) => `Name presets for ${site}`,
		ownRule: 'Your own rule',
		keep: "The Site's own file name",
		siftsName: "Sift's default name",
		/** The fold the words are kept under, counted. */
		tokensFold: (count: number) =>
			count === 1 ? 'Show the word you can add' : `Show the ${count} words you can add`,
		tokens: 'Choose a word to add it to the name.',
		tokensFor: (site: string) =>
			`Choose a word to add it to the name. Sift can fill in all of these words for ${site}.`,
		/* Which of the three states a Site's row is in. */
		shippedRule: (site: string, rule: string) =>
			`Sift names ${site} files ${rule} unless you type a rule.`,
		shippedKeep: (site: string) =>
			`Sift keeps the name ${site} gave each file unless you type a rule.`,
		chosenKeep: (site: string) => `Keeps the name ${site} gave each file, as you chose.`,
		typedRule: (rule: string) =>
			`Your rule. Clear the box to go back to Sift's default name, ${rule}.`,
		typedKeep: (site: string) =>
			`Your rule. Clear the box to keep the name ${site} gave each file.`,
		wouldBe: 'A file would be called',
		keeps: 'Files keep the name the Site gave them.'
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
