// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Backup pane's words, and what somebody can type to find them. */
import { counted } from '$lib/entity/entity-counts';
import { size } from '$lib/library/facts';
import type { Searchable } from './search';

export const COPY = {
	/* What a person needs before pressing: the one sentence always shown, that the media files are
	   not in a backup, then under it what is, how a library comes back and the admin password. */
	lede: [
		'A backup holds your Sift library, ',
		'not your media files',
		', so backing those up is up to you.'
	],
	holds:
		'A backup holds your Sift library: tags, ratings, People, collections and settings. It also holds the faces you confirmed, the covers you uploaded and the fingerprints that link them to your files.',
	comesBack:
		'To get everything back, restore the file and scan your folders again. Thumbnails and previews are generated again from your media. Saved Site cookies and tunnels come back only under the admin password they were saved with.',
	now: {
		name: 'Save a backup now',
		help: 'Save one file with your whole Sift library in the backup folder.',
		row: 'Your whole library, in one file',
		button: 'Save a backup',
		/* Where the press put it, said as the computer running Sift names the folder. */
		savedIn: (folder: string) => `Saved in ${folder}.`,
		/* The Sift app on that computer opens the folder; anywhere else, a copy comes to this device. */
		show: 'Show in folder',
		copy: 'Download a copy',
		copyLabel: (name: string) => `Download a copy of ${name}`,
		/* While the task runs: the share of its bytes written, as the Duplicate says its copy. */
		saving: (percent: number) => `Backing up\u{2026} ${percent}%`,
		/* Before the first byte is packed (the database copied and checked first): no figure yet. */
		starting: 'Backing up\u{2026}',
		lost: "Couldn't follow the backup. Tasks shows how it's going."
	},
	/** In place of a folder's size not measured yet, as Storage folders says it. */
	measuring: 'measuring',
	/** What the next file holds, read from the disk: `parts` is empty until the list is in. */
	fileHolds: (parts: string) =>
		`One file in the backup folder, beside the automatic backups, which Sift never deletes by itself. It holds the database${parts ? `, plus ${parts}` : ''}. On another device, you can download a copy once it's saved.`,
	automatic: 'Automatic backups',
	notLoaded: "Couldn't load these settings. Refresh the page to try again.",
	/** The backup task's When, drawn here as Faces draws its task's. */
	when: 'When it runs',
	besideData:
		"Backups are saved in the same folder as Sift's own data, on the same disk they protect. A folder on another drive survives that disk failing: choose one above, outside your libraries.",
	/* The Backup folder row: what an empty folder means, and the way back to it. */
	folderEmpty: "With Sift's own data",
	folderReset: "Use Sift's own folder",
	/** The backups in the folder whose names carry no library's mark. No rule deletes them. */
	unmarked: {
		name: 'Backups Sift leaves alone',
		says: "Delete backups you saved, or whose names don't say which library made them, since Sift never deletes these itself.",
		action: 'Delete',
		actionLabel: (day: string) => `Delete the backup from ${day}`,
		ask: 'Delete this backup?',
		binned: (name: string) => `${name} goes to the Recycle Bin. You can put it back from there.`,
		forGood: (name: string) =>
			`${name} is deleted permanently, because the backup folder's drive has no Recycle Bin.`,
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
		none: 'There are no automatic backups in the backup folder yet.',
		unreadable:
			"Sift can't read the backup folder right now, so it can't say what these figures would delete. Nothing was saved.",
		going: (n: number, bytes: number) =>
			`${counted(n)} older ${n === 1 ? 'backup' : 'backups'} would be deleted \u{2014} ${size(bytes) ?? ''}`,
		says: 'Nothing is deleted until you press Delete, and backups you saved yourself stay.',
		delete: (n: number) => `Delete ${counted(n)} ${n === 1 ? 'backup' : 'backups'}`,
		deleteLabel: (n: number) => `Delete ${counted(n)} older ${n === 1 ? 'backup' : 'backups'}`,
		cancel: 'Cancel',
		more: (n: number) => `Show ${counted(n)} more`,
		fewer: 'Show fewer',
		deleted: (n: number, bytes: number) =>
			`Deleted ${counted(n)} older ${n === 1 ? 'backup' : 'backups'}, ${size(bytes) ?? ''} in all.`
	},
	restore: {
		name: 'Restore from a backup',
		row: 'A backup file',
		help: 'Replace your whole Sift library with what is in the file, leaving your media files as they are.',
		choose: 'Choose a backup file'
	},
	confirm: {
		title: 'Restore from this backup?',
		consequence: (file: string) =>
			`Your tags, ratings, People, collections, settings, confirmed faces and uploaded covers are replaced by what is in ${file}. Your media files aren't touched, and this can't be undone.`,
		confirm: 'Restore'
	},
	/** The libraries on this device (`DatabaseSwitcher.svelte`): listed and made on General, imported
	 * from a file or from Stash here. */
	switcher: {
		name: 'Libraries',
		help: 'Open another library, create a new one, or duplicate this one.',
		lede: 'Sift opens one library at a time. Opening another restarts Sift on it for everyone using it, and signs you out. Nothing is moved or deleted.',
		byHand:
			"This copy of Sift was started by hand, so it can't restart itself on another library. Open the library the way this copy was started.",
		starting: (name: string) => `Sift is starting on ${name}\u2026`,
		checking: (name: string) => `Sift is checking ${name} after an update\u2026`,
		open: 'Open',
		marks: {
			current: 'Open right now',
			older: 'Created by an older Sift',
			newer: 'Created by a newer Sift',
			empty: 'Missing',
			unreadable: "Can't be read"
		},
		upgradeAsk: (name: string) => `Open ${name} and upgrade it?`,
		upgradeSays: (name: string) =>
			`${name} was last opened by an older Sift. Opening it upgrades it in one direction, so the older Sift can't open it afterwards. Sift saves a backup copy beside it first.`,
		upgrade: 'Open and upgrade',
		cancel: 'Cancel',
		forget: 'Remove from this list',
		/** The door beside a library's Open, and what is behind it. */
		more: (name: string) => `More for ${name}`,
		opensAtStart: 'Opens when Sift starts',
		openAtStart: 'Open this one when Sift starts',
		openLastAtStart: 'Open the last one used instead',
		cannotChoose: "Couldn't save which library opens at start. Try again in a moment.",
		cannotForget: "Couldn't take that library off the list. Try again in a moment.",
		/** Deleting a library in the libraries folder: to the Recycle Bin, its name typed first. */
		remove: {
			begin: 'Delete\u2026',
			ask: (name: string) => `Delete ${name}?`,
			says: (name: string) =>
				`${name} goes to the Recycle Bin with everything Sift keeps for it, and your media files stay where they are.`,
			more: "That's its database, the faces you confirmed, the covers you uploaded and every picture Sift created for it.",
			typeLabel: (name: string) => `Type ${name} to delete it`,
			confirm: 'Delete library',
			done: (name: string) => `${name} is in the Recycle Bin. You can put it back from there.`,
			failed: "Couldn't delete that library. Try again in a moment."
		},
		none: 'No other libraries yet. Create one below.',
		newLabel: 'New library',
		/** The heading over Migrate from Stash and Import a database file, on Backup and restore. */
		importLibrary: 'Import a library',
		newPlaceholder: 'Name',
		create: 'Create and open',
		createdHelp: 'It starts empty, with you as its admin and the same password.',
		createdIn: 'Created in ',
		/** Where a new library is kept: the libraries folder unless another is chosen. */
		where: {
			label: 'Where to keep it',
			help: 'Choose a folder on the computer running Sift for the next library you create.',
			default: 'In the libraries folder',
			reset: 'Use the libraries folder',
			title: 'Choose where to keep the new library'
		},
		chooseFile: 'Choose a database file\u2026',
		chooseSays:
			"A library's own sift.sqlite3 opens where it is. Any other Sift database, such as a backup, is copied into a new library folder beside it, named after the file. The file itself isn't changed.",
		importFile: 'Import a database file',
		/* From another computer: the picker of the computer running Sift opens only on its screen. */
		pickThere: (machine: string | null) =>
			`To choose a database file on ${machine ?? 'the computer running Sift'}, use the Sift app there. Its file picker can't be opened from here.`,
		importChoose: 'Choose a file\u2026',
		importName: (file: string) => `Name for the library created from ${file}`,
		importOpen: 'Import and open',
		importSays:
			"A backup or a Sift database becomes a new library of its own, and the library open now isn't changed. The file is uploaded to the computer running Sift.",
		cannotList: "Couldn't load the list of libraries. Refresh the page to try again.",
		stillSwitching:
			"Sift hasn't finished switching libraries yet and may still be starting. Refresh this page in a moment.",
		cannotSwitch: "Couldn't open that library. Try again in a moment.",
		/** Duplicate this library: a second library made from this one, beside "New library". */
		duplicate: {
			name: 'Duplicate this library',
			help: 'Create a second library from this one, with the same Users and passwords.',
			lede: "Creates a second library from this one, with every Tag, rating, Person, Collection, confirmed face and setting, and the same Users and passwords. It's created in the same location as your other libraries. You stay on this one, and can open the copy from the list whenever you want.",
			begin: 'Duplicate\u2026',
			nameLabel: 'Name for the copy',
			pictures: 'Copy the pictures Sift made',
			picturesHelp: (amount: string | null) =>
				`${amount === null ? '' : `${amount}. `}Without them, Sift generates the pictures again for the copy, which takes hours.`,
			warning:
				'The copy uses the same folders of files. Moving, renaming or deleting a file from disk in either library changes the real file for both.',
			room: (free: string) => `${free} free on the drive your libraries are on.`,
			start: 'Duplicate',
			cancel: 'Cancel',
			copying: (percent: number) => `Duplicating\u2026 ${percent}%`,
			ready: (name: string) => `${name} is ready. Open it from the list whenever you want.`,
			notFinished: "The copy didn't finish. Activity says why.",
			lost: "Couldn't follow the copy. Activity shows how it's going.",
			cannotMeasure: "Couldn't measure this library. Refresh the page to try again.",
			cannotStart: "Couldn't start the copy. Try again in a moment."
		},
		/** Bringing a Stash library in: read its database, then bring it into this library. */
		stash: {
			name: 'Migrate from Stash',
			help: "Read a copy of Stash's database file, stash-go.sqlite, leaving Stash untouched and changing nothing here until you say so.",
			choose: 'Choose\u2026',
			nothingChosen: 'Nothing chosen yet',
			pickerTitle: "Choose Stash's database file",
			pickerHelp:
				'Click through to the folder Stash keeps its database in, then choose stash-go.sqlite, one of its dated copies, or its config.yml.',
			pickerAtTop:
				'Click into a folder first. This is the list of folders Sift has, not a folder itself.',
			pickerNoFile:
				'Choose a file first: click through to the folder that holds it, then click the file.',
			useFolder: 'Use this folder',
			useFile: 'Use this file',
			read: 'Read it',
			readHeading: 'What the Stash library holds',
			readSays: (version: string) => `A Stash library, schema version ${version}. It holds:`,
			people: (n: number) => `${counted(n)} ${n === 1 ? 'person' : 'People'}`,
			sites: (n: number, under: number) =>
				`${counted(n)} ${n === 1 ? 'Site' : 'Sites'}, ${counted(under)} of them part of another`,
			tags: (n: number, one: number, several: number) =>
				`${counted(n)} ${n === 1 ? 'Tag' : 'Tags'}: ${counted(one)} filed under one parent, and ${counted(several)} under several, which come across at the top`,
			scenes: (n: number, rated: number) =>
				`${counted(n)} ${n === 1 ? 'file' : 'files'}, ${counted(rated)} of them rated`,
			images: (n: number, zipped: number) =>
				`${counted(n)} ${n === 1 ? 'picture' : 'pictures'}, ${counted(zipped)} of them inside zip files, which are found where they are`,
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
				"Sift creates a new library in the same location as this one, with the folders it matched, and opens it. Stash comes across once that library's first scan finishes, so its files are there to fill in.",
			create: 'Create and import',
			defaultName: 'From Stash',
			opening: (name: string) => `Opening ${name}\u2026`,
			stillOpening:
				"Sift hasn't finished opening the new library yet and may still be starting. Refresh this page in a moment.",
			cannotCreate: "Couldn't create the new library. Try again in a moment.",
			/* Only the kinds that have any: "0 Sites and 0 Tags" is a count of nothing said twice. */
			favorites: (people: number, sites: number, tags: number) => {
				const kinds = [
					[people, 'People'],
					[sites, 'Sites'],
					[tags, 'Tags']
				].filter(([n]) => Number(n) > 0);
				if (kinds.length === 0) return 'No favorites to bring across';
				const said = kinds.map(([n, kind]) => `${counted(Number(n))} ${kind}`);
				const list =
					said.length === 1 ? said[0] : `${said.slice(0, -1).join(', ')} and ${said.at(-1)}`;
				return `Favorites on ${list}, which stay favorites`;
			},
			matchedIds: (people: number, sites: number, scenes: number) =>
				`${counted(people)} People, ${counted(sites)} Sites and ${counted(scenes)} files matched to a stash-box, whose People and Sites stay linked`,
			filters: (all: number, over: number) =>
				`${counted(all)} saved filters, ${counted(over)} of them over files, which become saved searches where Sift can say them the same way`,
			matched: (n: number) =>
				`${n === 1 ? '1 of its folders matches a folder' : `${counted(n)} of its folders match folders`} in this library by name. Anything else is found by its fingerprint where it can be.`,
			noneMatched:
				'None of its folders match a folder in this library by name, so files are found by their fingerprints alone.',
			/* Everything that stays behind, said in full, one thing a line, under a fold on the
			   pane. */
			notComingFold: 'What stays behind in Stash',
			notComing: [
				'When anything was played or given an O. Stash made most of those dates up, so only the counts come across, with where you left off and how long you watched.',
				"What Stash kept for a file this library doesn't have. It waits, and comes across once the file is in Sift.",
				'The pictures on People, Sites and Tags, unless you choose to bring them.',
				'The cover Stash chose for a file. Sift picks its own.',
				"A gallery's own date, rating, Site, People, Tags, links, chapters and custom fields. Its pictures become a Photo Set with its name.",
				"A group's own picture, date, rating, Site, director, description, Tags, links, custom fields and the groups inside it. Its files become a Collection, in its order.",
				"Stash-box links on files. Sift finds a file's stash-box match itself.",
				"Saved filters over anything but files and pictures, and those Sift can't say the same way.",
				"Stash's own settings, scrapers and plugins, and its ignore auto-tag marks.",
				'A field Sift has no place for, such as a director, a weight or a custom field, isn\'t lost. Sift writes it into the details, on one line that starts "From Stash:".'
			],
			bringIn: 'Import into this library\u2026',
			bringInAgain: 'Import again\u2026',
			ran: (when: string) => `It came across ${when}.`,
			changes:
				"This fills in the files this library holds, with the People, Sites and Tags on them. What Stash kept for a file this library doesn't have waits, and Sift brings it across once that file is here. It never changes what's already written here, and it never adds a file.",
			/** What waits for its file, listed after a run: each one by name and by where Stash had it. */
			waitingFold: (n: number) => `Show all ${counted(n)} waiting for their files`,
			waitingLede:
				'Sift brings each across once its file is here, with what is listed under it. The paths are where Stash had them.',
			waitingNoun: 'waiting',
			/** What one waiting row is: a picture, or else a file (Stash's own word for it is not ours). */
			kindOf: (kind: string) => (kind === 'image' ? 'Picture' : 'File'),
			stars: (n: number) => (n === 1 ? '1 star' : `${counted(n)} stars`),
			markerAt: (title: string, at: string) => (title ? `${title} at ${at}` : `A marker at ${at}`),
			markersAre: (list: string) => `Markers: ${list}`,
			peopleAre: (list: string) => `People: ${list}`,
			sitesAre: (list: string) => `Sites: ${list}`,
			tagsAre: (list: string) => `Tags: ${list}`,
			cannotListWaiting: "Couldn't load what waits for its files. Refresh the page to try again.",
			confirm: 'Import',
			cancel: 'Cancel',
			running: (percent: number) => `Importing\u2026 ${percent}%`,
			finished: 'Finished. Activity says what came across.',
			lost: "Couldn't follow it. Activity shows how it's going.",
			cannotRead: "Couldn't read that file. Try again in a moment.",
			cannotRun: "Couldn't start the import. Try again in a moment."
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
		help: COPY.switcher.help,
		keywords:
			'switch switcher change libraries library database sqlite file another second archive external drive open browse backup copy new create make empty import upload delete remove recycle bin forget default startup start launch first'
	},
	{
		name: COPY.switcher.newLabel,
		key: 'general.new_library',
		section: 'general',
		help: COPY.switcher.createdHelp,
		keywords: 'new create make add empty fresh another second library start over'
	},
	{
		name: COPY.switcher.where.label,
		key: 'general.new_library_folder',
		section: 'general',
		help: COPY.switcher.where.help,
		keywords: 'new library folder where place drive location keep store create elsewhere'
	},
	{
		name: COPY.switcher.duplicate.name,
		key: 'general.duplicate',
		section: 'general',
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
		keywords: 'duplicate copy pictures thumbnails previews generated'
	},
	{
		name: COPY.switcher.importFile,
		key: 'backup.import',
		section: 'backup',
		keywords: 'import database file sqlite library open'
	}
];
