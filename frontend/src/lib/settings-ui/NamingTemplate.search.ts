// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Searchable } from './search';
import { NO_DOWNLOAD_FOLDER } from '$lib/library/destinations.svelte';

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
	picker: {
		title: 'Choose the download folder',
		help: OUTSIDE,
		use: 'Use this folder'
	},
	siteFolder: 'Download folder',
	defaultFolder: 'Download folder',
	notSet: NO_DOWNLOAD_FOLDER,
	perSite: {
		name: 'Per-Site settings',
		help: 'Use a different folder, filename template or downloader for one Site.'
	},
	noneYet: 'No Sites have their own settings yet.',
	addSite: 'Give a Site its own settings',
	followFolder: 'Default',
	reset: "Remove this Site's settings",
	resetSite: (site: string) => `Remove the settings for ${site}`,
	afterReset: (site: string) =>
		`${site} will use your default download folder and filename template, and Sift chooses the downloader.`,
	folderFor: (site: string) => `Download folder for ${site}`,
	downloader: 'Downloader',
	downloaderFor: (site: string) => `Downloader for ${site}`,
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
		tokensFold: (count: number) =>
			count === 1 ? 'Show the word you can add' : `Show the ${count} words you can add`,
		tokens: 'Choose a word to add it to the filename.',
		tokensFor: (site: string) =>
			`Choose a word to add it to the filename. All of these work with ${site}.`,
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
