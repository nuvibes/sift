// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Backup pane's words, and what somebody can type to find them. */
import { counted } from '$lib/entity/entity-counts';
import { size } from '$lib/library/facts';
import type { Searchable } from './search';

export const COPY = {
	/* What a person needs before pressing: the one sentence always shown, that the media files are
	   not in a backup, then under it what is, how a library comes back and the admin password. */
	lede: [
		'Backups include your Sift library, but ',
		'not your media files',
		'. Back those up separately.'
	],
	holds:
		'Backups include your Tags, ratings, People, Collections, settings, faces Sift learned from, uploaded covers, and the fingerprints that match them to your files.',
	comesBack:
		'To restore everything, restore the backup and scan your folders again. Sift generates new thumbnails and previews. You need the admin password from when you saved the backup to restore cookies and tunnels.',
	now: {
		name: 'Save a backup now',
		help: 'Save your whole Sift library as one file in your backup folder.',
		row: 'Your whole library, in one file',
		button: 'Save a backup',
		/* Where the press put it, said as the computer running Sift names the folder. */
		savedIn: (folder: string) => `Saved in ${folder}.`,
		/* The Sift app on that computer opens the folder; anywhere else, a copy comes to this device. */
		show: 'Show in folder',
		copy: 'Download a copy',
		copyLabel: (name: string) => `Download a copy of ${name}`,
		/* While the task runs: the share of its bytes written, as the Duplicate says its copy. */
		saving: (percent: number) => `Backing up\u2026 ${percent}%`,
		/* Before the first byte is packed (the database copied and checked first): no figure yet. */
		starting: 'Backing up\u{2026}',
		lost: 'Sift lost track of the backup. Check it in Activity.'
	},
	/** In place of a folder's size not measured yet, as Storage folders says it. */
	measuring: 'measuring',
	/** What the next file holds, read from the disk: `parts` is empty until the list is in. */
	fileHolds: (parts: string) =>
		`Save your whole library as one file, including the database ${parts ? `, plus ${parts}` : ''}.`,
	fileMore:
		"Sift saves the file in your backup folder and never deletes it automatically. On another device, you can download a copy when it's done.",
	automatic: 'Automatic backups',
	notLoaded: "Sift couldn't load these settings. Reload the page to try again.",
	/** The backup task's When, drawn here as Faces draws its task's. */
	when: 'When to run',
	/** The facts a phone reads beside it. */
	folder: 'Backup folder',
	newest: 'Newest backup',
	besideData:
		'Your backups and library are on the same disk, so you could lose both if it fails. Choose a backup folder on another drive above.',
	/* The Backup folder row: what an empty folder means, and the way back to it. */
	folderEmpty: 'Default folder',
	folderReset: 'Use the default folder',
	/** The backups in the folder whose names carry no library's mark. No rule deletes them. */
	unmarked: {
		name: 'Backups Sift leaves alone',
		says: "Delete backups you don't need anymore. Sift never deletes backups you saved yourself or backups from an unknown library.",
		action: 'Delete',
		actionLabel: (day: string) => `Delete the backup from ${day}`,
		ask: 'Delete this backup?',
		binned: (name: string) =>
			`${name} goes to the Recycle Bin. You can restore it until you empty the Recycle Bin.`,
		forGood: (name: string) =>
			`This permanently deletes ${name}, because the backup folder's drive doesn't have a Recycle Bin.`,
		confirm: 'Delete backup'
	},
	/** Which automatic backups the figures keep, and what lowering one would delete first. */
	kept: {
		name: 'Backups kept now',
		/* Why each is kept: a word beside its day, never a colour alone. Strongest first. */
		reasons: {
			by_hand: 'Saved by you',
			month: 'Monthly',
			week: 'Weekly',
			day: 'Daily',
			newest: 'Newest'
		} as Record<string, string>,
		none: 'No automatic backups yet.',
		unreadable:
			"Sift can't open the backup folder, so it didn't save your new numbers. Check that the folder's drive is connected, then try again.",
		/** One by its day; more are counted, over the list that shows each. */
		going: (days: readonly string[], bytes: number) =>
			`${days.length === 1 ? `The backup from ${days[0]}` : `${counted(days.length)} older backups`} would be deleted (${size(bytes) ?? ''})`,
		says: "Sift doesn't delete anything until you click Delete, and it keeps backups you saved yourself.",
		delete: (n: number) => `Delete ${counted(n)} ${n === 1 ? 'backup' : 'backups'}`,
		deleteLabel: (n: number) => `Delete ${counted(n)} older ${n === 1 ? 'backup' : 'backups'}`,
		cancel: 'Cancel',
		noun: 'backups',
		deleted: (days: readonly string[], bytes: number) =>
			days.length === 1
				? `Deleted the backup from ${days[0]}, ${size(bytes) ?? ''}.`
				: `Deleted ${counted(days.length)} older backups, ${size(bytes) ?? ''} in all.`
	},
	restore: {
		name: 'Restore from a backup',
		row: 'A backup file',
		help: "Replace your current library with a backup. This doesn't change your media files.",
		choose: 'Choose a backup file'
	},
	confirm: {
		title: 'Restore from this backup?',
		consequence: (file: string) =>
			`This replaces your Tags, ratings, People, Collections, settings, faces Sift learned from and uploaded covers with the ones in ${file}. You can't undo this. It doesn't change your media files.`,
		confirm: 'Restore'
	},
	/** The libraries on this device (`DatabaseSwitcher.svelte`): listed and made on General, imported
	 * from a file or from Stash here. */
	switcher: {
		name: 'Libraries',
		help: 'Open another library, create a new one or duplicate this one.',
		lede: 'A separate library has its own folders, People, Tags and Users. Sift opens one library at a time. Opening another one restarts Sift for everyone using it and signs you out.',
		ledeMore: "Opening another library doesn't move or delete anything.",
		byHand:
			"Sift can't restart itself with another library because you started it manually. Open the library the same way you started Sift.",
		starting: (name: string) => `Starting Sift on ${name}\u2026`,
		checking: (name: string) => `Checking ${name} after an update\u2026`,
		open: 'Open',
		marks: {
			current: 'Open now',
			older: 'From an older version of Sift',
			newer: 'From a newer version of Sift',
			empty: 'Missing',
			unreadable: "Can't be read"
		},
		upgradeAsk: (name: string) => `Open ${name} and upgrade it?`,
		upgradeSays: (name: string) =>
			`${name} is from an older version of Sift. Opening it here upgrades it permanently, so older versions can't open it. Sift saves a backup first.`,
		upgrade: 'Open and upgrade',
		cancel: 'Cancel',
		forget: 'Remove from this list',
		/** The door beside a library's Open, and what is behind it. */
		more: (name: string) => `More for ${name}`,
		opensAtStart: 'Opens when Sift starts',
		openAtStart: 'Open this library when Sift starts',
		openLastAtStart: 'Open the last used library instead',
		cannotChoose: "Sift couldn't save which library opens at start. Try again in a moment.",
		cannotForget: "Sift couldn't remove that library from the list. Try again in a moment.",
		/** Deleting a library in the libraries folder: to the Recycle Bin, its name typed first. */
		remove: {
			begin: 'Delete\u2026',
			ask: (name: string) => `Delete ${name}?`,
			says: (name: string) =>
				`${name} and all of its Sift data go to the Recycle Bin. This doesn't delete your media files.`,
			more: "This deletes the library's database, faces Sift learned from, uploaded covers and generated pictures.",
			typeLabel: (name: string) => `Type ${name} to delete it`,
			confirm: 'Delete library',
			done: (name: string) =>
				`${name} is in the Recycle Bin. You can restore it until you empty the Recycle Bin.`,
			failed: "Sift couldn't delete that library. Try again in a moment."
		},
		none: 'No other libraries yet.',
		newLabel: 'New library',
		/** The heading over Migrate from Stash and Import a database file, on Backup and restore. */
		importLibrary: 'Import a library',
		newPlaceholder: 'Name',
		create: 'Create and open',
		createdHelp: 'Create an empty library with you as its admin. It uses the same password.',
		createdIn: 'Created in ',
		/** Where a new library is kept: the libraries folder unless another is chosen. */
		where: {
			label: 'New library location',
			help: 'Choose a folder for the next library you create, for example on a larger drive.',
			default: 'In the libraries folder',
			reset: 'Use the libraries folder',
			title: 'Choose where to keep the new library'
		},
		chooseFile: 'Choose a database file\u2026',
		chooseSays: 'Create a library from a backup or a Sift database from another device.',
		chooseMore:
			"Sift opens a library's own sift.sqlite3 file from its current location. It copies any other Sift database to a new library folder in the same location, and doesn't change the original.",
		importFile: 'Import a database file',
		/* From another computer: the picker of the computer running Sift opens only on its screen. */
		pickThere: (machine: string | null) =>
			`To choose a database file on ${machine ?? 'the computer running Sift'}, use the Sift app there.`,
		importChoose: 'Choose a file\u2026',
		importName: (file: string) => `Name for the library created from ${file}`,
		importOpen: 'Import and open',
		importSays:
			"Create a new library from a backup or a Sift database. This doesn't change your current library.",
		importMore: 'This uploads the file to the computer running Sift.',
		cannotList: "Sift couldn't load the list of libraries. Reload the page to try again.",
		stillSwitching: 'Sift is still opening the library. Reload this page in a moment.',
		cannotSwitch: "Sift couldn't open that library. Try again in a moment.",
		/** Duplicate this library: a second library made from this one, beside "New library". */
		duplicate: {
			name: 'Duplicate this library',
			help: 'Create a copy of this library, so you can try changes without affecting the original.',
			lede: 'The copy includes every Tag, rating, Person, Collection, face Sift learned from and setting, with the same Users and passwords. You stay on this library, and can open the copy from the list at any time.',
			ledeMore: 'Sift creates the copy in the same location as your other libraries.',
			begin: 'Duplicate\u2026',
			nameLabel: 'Name for the copy',
			pictures: 'Copy generated pictures',
			picturesHelp: (amount: string | null) =>
				`${amount === null ? '' : `${amount}. `}Leave these out to save space. Sift generates them again in the copy, which takes hours.`,
			warning:
				'Both libraries use the same folders. If you move, rename or delete a file from disk in one library, it affects the other one too.',
			room: (free: string) => `${free} free on the drive with your libraries.`,
			start: 'Duplicate',
			cancel: 'Cancel',
			copying: (percent: number) => `Duplicating\u2026 ${percent}%`,
			ready: (name: string) => `${name} is ready. You can open it from the list.`,
			notFinished: "The copy didn't finish. See why in Activity.",
			lost: 'Sift lost track of the copy. Check it in Activity.',
			cannotMeasure:
				"Sift couldn't calculate how much space the copy needs. Reload the page to try again.",
			cannotStart: "Sift couldn't start the copy. Try again in a moment."
		},
		/** Bringing a Stash library in: read its database, then bring it into this library. */
		stash: {
			name: 'Migrate from Stash',
			help: "Import your People, Sites, Tags, ratings and markers from Stash. This doesn't change your Stash library.",
			choose: 'Choose\u2026',
			helpMore:
				"Sift uses a copy of stash-go.sqlite, and doesn't change anything until you click Import.",
			nothingChosen: 'No file chosen yet',
			pickerTitle: "Choose Stash's database file",
			pickerHelp:
				"Open Stash's data folder, then choose stash-go.sqlite, one of its dated copies, or its config.yml.",
			pickerAtTop: 'Open a folder in this list first, then choose the one you want.',
			pickerNoFile: 'Open the folder that contains the file, then select the file.',
			useFolder: 'Use this folder',
			useFile: 'Use this file',
			read: 'Read the database',
			readHeading: "What's in your Stash library",
			readSays: (version: string) => `This Stash library (schema version ${version}) includes:`,
			people: (n: number) => `${counted(n)} ${n === 1 ? 'Person' : 'People'}`,
			sites: (n: number, under: number) =>
				`${counted(n)} ${n === 1 ? 'Site' : 'Sites'}, ${counted(under)} of them part of another`,
			tags: (n: number, one: number, several: number) =>
				`${counted(n)} ${n === 1 ? 'Tag' : 'Tags'}: ${counted(one)} under one parent Tag, and ${counted(several)} under several, which Sift imports at the top level`,
			scenes: (n: number, rated: number) =>
				`${counted(n)} ${n === 1 ? 'file' : 'files'}, ${counted(rated)} of them rated`,
			images: (n: number, zipped: number) =>
				`${counted(n)} ${n === 1 ? 'picture' : 'pictures'}, ${counted(zipped)} of them inside .zip files, which can stay zipped`,
			galleries: (n: number) =>
				n === 1
					? '1 gallery, which becomes a Photo Set'
					: `${counted(n)} galleries, which become Photo Sets`,
			markers: (n: number) =>
				n === 1
					? '1 marker, which becomes a Loop on its video'
					: `${counted(n)} markers, which become Loops on their videos`,
			intoNew: 'Import into a new library\u2026',
			newName: 'Name for the new library',
			newSays:
				"Sift creates a new library with the folders it matched in Stash and opens it. Sift imports your Stash data after the new library's first scan.",
			create: 'Create and import',
			defaultName: 'From Stash',
			opening: (name: string) => `Opening ${name}\u2026`,
			stillOpening: 'Sift is still opening the new library. Reload this page in a moment.',
			cannotCreate: "Sift couldn't create the new library. Try again in a moment.",
			/* Only the kinds that have any: "0 Sites and 0 Tags" is a count of nothing said twice. */
			favorites: (people: number, sites: number, tags: number) => {
				const kinds = [
					[people, 'People'],
					[sites, 'Sites'],
					[tags, 'Tags']
				].filter(([n]) => Number(n) > 0);
				if (kinds.length === 0) return 'No favorites to import';
				const said = kinds.map(([n, kind]) => `${counted(Number(n))} ${kind}`);
				const list =
					said.length === 1 ? said[0] : `${said.slice(0, -1).join(', ')} and ${said.at(-1)}`;
				return `Favorites on ${list}, which stay favorites`;
			},
			matchedIds: (people: number, sites: number, scenes: number) =>
				`${counted(people)} People, ${counted(sites)} Sites and ${counted(scenes)} files matched to a stash-box, whose People and Sites stay linked`,
			filters: (all: number, over: number) =>
				`${counted(all)} saved filters, ${counted(over)} of them for files, which become saved searches where Sift has the same filter`,
			/** One pair of folders by name; more are counted, over the fold that lists each pair. */
			matched: (pairs: readonly (readonly [string, string])[]) =>
				`${pairs.length === 1 ? `Stash's folder ${pairs[0][0]} is matched to ${pairs[0][1]}` : `${counted(pairs.length)} of Stash's folders match folders`} in this library by name. Sift matches the rest using their fingerprints.`,
			matchedFold: 'Show which',
			matchedPair: (theirs: string, here: string) => `${theirs} is matched to ${here}`,
			matchedNoun: 'folders',
			noneMatched:
				"None of Stash's folders match a folder in this library by name, so Sift matches files using their fingerprints.",
			/* Everything that stays behind, said in full, one thing a line, under a fold on the
			   pane. */
			notComingFold: "What Sift doesn't import from Stash",
			notComing: [
				'The dates you played files or used the O counter, because Stash estimates most of them. Sift does import the counts, your last position and your total viewing time.',
				"Details of files that aren't in this library yet. Sift imports them after you import the files.",
				'Pictures of People, Sites and Tags, unless you turn on Import pictures from Stash.',
				'The cover you chose for a file.',
				"A gallery's date, rating, Site, People, Tags, links, chapters and custom fields. Its pictures become a Photo Set with the same name.",
				"A group's picture, date, rating, Site, director, description, Tags, links, custom fields and subgroups. Its files become a Collection in the same order.",
				'Stash-box links on files. Sift finds these itself.',
				"Saved filters that Sift doesn't support, or that aren't for files or pictures.",
				"Stash's settings, scrapers, plugins and ignore auto-tag settings.",
				'Sift adds details it doesn\'t have a field for, such as a director or weight, to the file\'s description after "From Stash:".'
			],
			bringIn: 'Import into this library\u2026',
			bringInAgain: 'Import again\u2026',
			ran: (when: string) => `Imported from Stash ${when}.`,
			changes:
				"This adds details from Stash to the files in this library, along with their People, Sites and Tags. It doesn't replace your existing details or add any files.",
			waitingLede:
				"These Stash files aren't in this library yet. Sift adds their details after you import them. The path shows where the file is in Stash.",
			waitingNoun: 'waiting',
			/** What one waiting row is: a picture, or else a file (Stash's own word for it is not ours). */
			kindOf: (kind: string) => (kind === 'image' ? 'Picture' : 'File'),
			stars: (n: number) => (n === 1 ? '1 star' : `${counted(n)} stars`),
			markerAt: (title: string, at: string) => (title ? `${title} at ${at}` : `A marker at ${at}`),
			markersAre: (list: string) => `Markers: ${list}`,
			peopleAre: (list: string) => `People: ${list}`,
			sitesAre: (list: string) => `Sites: ${list}`,
			tagsAre: (list: string) => `Tags: ${list}`,
			cannotListWaiting:
				"Sift couldn't load the list of files that aren't in this library yet. Reload the page to try again.",
			confirm: 'Import',
			cancel: 'Cancel',
			running: (percent: number) => `Importing\u2026 ${percent}%`,
			finished: 'Done. See what Sift imported in Activity.',
			lost: 'Sift lost track of the import. Check it in Activity.',
			cannotRead: "Sift couldn't read that file. Try again in a moment.",
			cannotRun: "Sift couldn't start the import. Try again in a moment."
		}
	}
} as const;

export const SEARCHABLE: Searchable[] = [
	{
		name: COPY.now.name,
		key: 'backup.now',
		section: 'backup',
		help: COPY.now.help,
		keywords: 'backup back up export save copy snapshot archive protect'
	},
	{
		name: COPY.restore.name,
		key: 'backup.restore',
		section: 'backup',
		help: COPY.restore.help,
		keywords: 'restore import recover undo move to another computer migrate'
	},
	{
		name: COPY.switcher.name,
		key: 'general.libraries',
		section: 'general',
		admin: true,
		help: COPY.switcher.help,
		keywords:
			'switch switcher change libraries library database sqlite file another second archive external drive open browse backup copy new create make empty import upload delete remove recycle bin forget default startup start launch first'
	},
	{
		name: COPY.switcher.newLabel,
		key: 'general.new_library',
		section: 'general',
		admin: true,
		help: COPY.switcher.createdHelp,
		keywords: 'new create make add empty fresh another second library start over'
	},
	{
		name: COPY.switcher.where.label,
		key: 'general.new_library_folder',
		section: 'general',
		admin: true,
		help: COPY.switcher.where.help,
		keywords: 'new library folder where place drive location keep store create elsewhere'
	},
	{
		name: COPY.switcher.duplicate.name,
		key: 'general.duplicate',
		section: 'general',
		admin: true,
		help: COPY.switcher.duplicate.help,
		keywords: 'duplicate copy clone second library same users test try experiment sandbox'
	},
	{
		name: COPY.switcher.stash.name,
		key: 'backup.stash',
		section: 'backup',
		help: COPY.switcher.stash.help,
		keywords: 'stash migrate migration import move from stash performers studios scenes markers'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.now.row,
		section: 'backup',
		keywords: 'save backup now whole library one file export download copy show folder'
	},
	{
		name: COPY.automatic,
		key: 'backup.automatic',
		section: 'backup',
		keywords:
			'automatic backups schedule when how often time of day rotate keep how many every day week month daily weekly monthly retention grandfather father son older'
	},
	{
		name: COPY.kept.name,
		key: 'backup.kept',
		section: 'backup',
		keywords:
			'kept backups which why daily weekly monthly newest delete older prune clean up free space size'
	},
	{
		name: COPY.switcher.importLibrary,
		key: 'backup.import_library',
		section: 'backup',
		keywords: 'import another library stash database file migrate open beside'
	},
	{
		name: COPY.unmarked.name,
		key: 'backup.unmarked',
		section: 'backup',
		help: COPY.unmarked.says,
		keywords:
			'old older backups more than kept why ten extra unmarked unrecognized another library delete remove clean up folder'
	},
	{
		name: COPY.restore.row,
		section: 'backup',
		keywords: 'restore backup file upload bring back'
	},
	{
		name: COPY.switcher.duplicate.pictures,
		section: 'general',
		admin: true,
		keywords: 'duplicate copy pictures thumbnails previews generated'
	},
	{
		name: COPY.switcher.importFile,
		key: 'backup.import',
		section: 'backup',
		keywords: 'import database file sqlite library open'
	}
];
