// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Faces pane's own words, and its search entries built from the same objects, so a heading
 * on the pane and the result a search finds cannot say two different things. */
import type { Searchable } from './search';
import { counted, filesSaid } from '$lib/entity/entity-counts';
import type { FaceSettings } from '$lib/people/faces.svelte';
import { onRecord } from '$lib/shell/when';
import { sayLeft } from '$lib/jobs/family';
import { COUNTING_THE_LIBRARY } from '$lib/jobs/calculating';
import { heldFaces } from '$lib/people/thin-fingerprints';

/** The top of the pane: the switch and the status line. */
const RECOGNIZE_FACES = {
	name: 'Recognize faces',
	help: 'Find and group the faces in your library, so you name a person once.'
};

/** Deleting every face and everything learned from them. */
export const DELETE_FACE_DATA = {
	name: 'Delete face data',
	help: 'Delete every face Sift found and everything it learned from them, leaving your files as they are.'
};

/** Who Sift can recognize, and the two ways to teach it many people in one go. */
const PEOPLE_KNOWN = {
	name: 'People Sift can recognize',
	help: 'See everyone Sift can recognize from faces or starter pictures, so you can check before adding someone.'
};

/* What the table's Faces learned from column counts, folded under the table: every reference but a
   starter, which has its own column. */
const FACES_LEARNED_FROM =
	"Faces learned from is how many faces teach Sift to recognize someone, including faces you named, faces you imported and faces Sift recognized most surely. Once someone has 20 faces you named or imported, Sift also learns from the faces it recognizes most surely. Point at a face on the person's Recognized tab in Organize to see whether Sift uses it. A face too small or blurred to learn from still gets the name, but Sift doesn't learn from it.";

/* The official word for what Sift learns from a face. */
const FACIAL_FINGERPRINTS = {
	name: 'Facial fingerprints',
	help: 'Let another Sift library recognize the same people by copying what Sift learned about their faces, without your files.'
};

/* The group is named for what it makes; its one row is the folder import, the address kept. */
const CREATING_FINGERPRINTS = {
	name: 'Creating facial fingerprints',
	help: 'Teach Sift many people together from photos you already keep, one subfolder for each person.'
};

/* Held entries no face in the library matches yet: who, how many faces, and from which file. */
const WAITING_FOR_A_FACE = {
	name: 'Waiting for a matching face',
	help: 'Create or remove people you imported from a file or folder who match no face in your library yet.'
};

/** The words the pane writes itself, in one place: the status line, the two pages one level in,
 * and the rows on them that are not registered settings. */
/** What removing a file takes out: "42 faces added to People, 3 people waiting for a matching face". */
function fileHolds(faces: number, waiting: number): string {
	return `${faces.toLocaleString()} ${faces === 1 ? 'face' : 'faces'} added to People, ${waiting.toLocaleString()} ${waiting === 1 ? 'person' : 'people'} waiting for a matching face`;
}

export const COPY = {
	lede: 'Set up face recognition, and see who Sift can recognize in your files.',
	status: {
		off: 'Turned off. The faces Sift already found are kept.',
		notReady: "On, but the models aren't downloaded yet.",
		notRunning: (problem: string) => `Not running. ${problem}`,
		ready: (device: string) => `Ready. Running on ${device}.`,
		checking: 'Sift is still checking whether the models run on the GPU or the CPU.',
		never: (count: number, unread = 0) =>
			`${count.toLocaleString()} ${count === 1 ? 'file' : 'files'} not scanned for faces yet${unread > 0 ? `, and ${counted(unread)} more waiting for the Scan task` : ''}.`,
		/* Files not read yet, in Importing's words for its Scan stage. */
		unread: (count: number) => `${filesSaid(count)} waiting for the Scan task.`,
		older: (count: number) =>
			`${count.toLocaleString()} ${count === 1 ? 'file was' : 'files were'} scanned with older settings.`,
		last: (when: string) => `Last scan ended ${when}.`,
		lastCanceled: (when: string) => `Last scan was canceled ${when}.`
	},
	more: {
		label: 'More settings',
		help: 'Choose the device, models, lowest face quality and longest time on one file, or group or scan everything again.',
		action: 'Edit'
	},
	models: {
		label: 'Models',
		help: 'Download the models Sift recognizes faces with, or copy their files to the computer running Sift yourself.',
		download: 'Download the models',
		downloading: 'Downloading\u2026',
		bar: 'Downloading the models',
		again: 'Download the models again',
		/** The press beside that row: the row already names what it downloads. */
		againPress: 'Download',
		againHelp: 'Download the models again only if a file is damaged.',
		/* Said when a search or a link lands on a row drawn only once the models are here: the
		   press that brings them is rung in its place. */
		notReady: (row: string) =>
			`\u201c${row}\u201d is shown once the models are on the computer running Sift. To get the models, press \u201cDownload the models\u201d.`,
		size: 'The download is a few hundred megabytes. You can leave this screen and follow or cancel the download in Activity. A canceled download keeps what it already has, so starting again downloads only the rest.',
		couldNotStart:
			"Couldn't start the download. Check that the computer running Sift is connected to the internet, or copy the model files to it yourself."
	},
	sweep: {
		label: 'Identifying all files again',
		cancel: 'Cancel scan',
		canceling: 'Canceling\u2026',
		leave:
			'The scan continues if you leave this screen, and you can follow or cancel it in Activity. Canceling keeps every face already found.',
		/* Said when a search or a link lands on the row while no such scan runs: the row is
		   drawn only during one, and the press that starts one is rung in its place. */
		/* The files the scan couldn't read: one named between the two, more counted, then why. */
		couldNotRead: "couldn't be read.",
		couldNotReadMany: (count: number) => `${filesSaid(count)} couldn't be read.`,
		aFile: 'A file',
		showWhich: 'Show which',
		unreadPage: "Files that couldn't be read",
		notRunning:
			'\u201cIdentifying all files again\u201d is shown only while every file is being identified again. \u201cIdentify all files again\u201d starts one.'
	},
	forget: {
		label: 'Face data',
		help: DELETE_FACE_DATA.help
	},
	lists: {
		people: PEOPLE_KNOWN,
		learnedFrom: FACES_LEARNED_FROM,
		packs: FACIAL_FINGERPRINTS,
		folder: CREATING_FINGERPRINTS,
		waiting: WAITING_FOR_A_FACE,
		/** What Show N more counts under a list of People. */
		noun: 'people'
	},
	pack: {
		/** The line under the export: who the file would carry, recognized and waiting. */
		known: (people: number, waiting = 0) => {
			const more = `${waiting.toLocaleString()} ${waiting === 1 ? 'person' : 'people'}`;
			if (people === 0) {
				return waiting === 0
					? "Sift can't recognize anyone yet, and nobody is waiting for a matching face, so there's nothing to export."
					: `Sift can't recognize anyone yet. The file will hold the ${more} waiting for a matching face.`;
			}
			const known = `Sift can recognize ${people.toLocaleString()} ${people === 1 ? 'person' : 'people'}`;
			if (waiting === 0) return `${known}.`;
			return `${known}, and ${waiting.toLocaleString()} more ${waiting === 1 ? 'is' : 'are'} waiting for a matching face.`;
		},
		/* Said while recognition is off: the switch's registered name goes between, as a link. */
		exportNeedsSwitch: ['Export works while ', ' is on.'] as const,
		couldNotRead: "Couldn't read who Sift can recognize. Reload the page to try again.",
		/** Why a person in the Choose people sheet stays out: the marks a swap refuses too. */
		keptOut: (mark: 'local' | 'swap') =>
			mark === 'local'
				? "Kept local, so they aren't exported"
				: "Kept out of swaps, so they aren't exported",
		/* One row: choosing the file is the press, as with any import. */
		import: 'Import a facial fingerprints file',
		importHelp:
			'Choose a file another Sift library exported, and Sift recognizes its people here without adding anything to your library.',
		importMore: 'Importing the same file twice adds nothing the second time.',
		importAction: 'Import file',
		export: "Export your library's facial fingerprints",
		exportHelp:
			'Save what Sift learned about everyone it can recognize as one file for another Sift library, without your files.',
		exportAction: 'Export',
		/* The row's press sends everyone; this opens the sheet that chooses, either way round. */
		choose: 'Choose people',
		pickTitle: 'Choose who goes in the export',
		/** The two ways the sheet starts, chosen at its head and remembered for the account. */
		wayLabel: 'Who goes in the file',
		ways: {
			except: 'Include everyone, except the people you pick',
			only: 'Include only the people you pick'
		},
		/** The line under the title: who is in the file as the sheet opens, and what a tick does. */
		pickSubject: (way: 'except' | 'only', everyone: number) =>
			way === 'except'
				? `All ${everyone.toLocaleString()} ${everyone === 1 ? 'person is' : 'people are'} in the file. Untick anyone you want to leave out.`
				: 'Nobody is in the file yet. Tick everyone you want to include.',
		/** The sheet's own press, saying who the file will carry: one person by name, more counted. */
		pickConfirm: (going: number, only = '1 person') =>
			going === 1 ? `Export ${only}` : `Export ${going.toLocaleString()} people`,
		pictures: 'Include their face pictures',
		picturesHelp:
			'Let a Sift with a different face model use the file, by measuring the faces again from the pictures.',
		picturesMore:
			"Facial fingerprints are numbers made by one face model, and a Sift set to a different model can't compare them. Without the pictures, no picture of a real face leaves the computer running Sift.",
		/** The saved file's name: the library's, what it holds, and the day it was made. */
		fileName: (library: string, day: string) => `${library} facial fingerprints ${day}.zip`,
		notOne:
			"That file doesn't hold facial fingerprints. Choose a file another Sift library exported.",
		couldNotAdd: "Couldn't add the people from that file.",
		couldNotSave: "Couldn't save the file.",
		nobodyLeft: "Everyone was left out, so there's nothing to export.",
		/* Said after a file taken in while recognition is off: the People are kept and wait. */
		waitsForSwitch: ["Sift won't recognize anyone until ", ' is on.'] as const,
		busy: 'Importing\u2026'
	},
	folder: {
		/* One row: choosing the folder is the press. */
		import: 'Create facial fingerprints from a folder',
		importHelp:
			'Choose a folder with a subfolder of photos named after each person, and Sift learns to recognize them.',
		importMore:
			"Sift keeps the face it learns from each photo and doesn't add the photo to your library. Importing the same folder twice adds nothing the second time.",
		importAction: 'Import folder',
		busy: 'Importing\u2026'
	},
	waiting: {
		/** How many faces, and how many confirmed faces the file said they had: "4 faces",
		 *  "3 confirmed faces", "64 faces of 210 confirmed". See `heldFaces`. */
		faces: heldFaces,
		/** Where an entry came from and when: "From Studio Faces, today". */
		from: (source: string, when: string) => `From ${source}, ${when}`,
		none: 'No one is waiting.',
		/** The box over the list, named for a screen reader; it shows "Type to filter". */
		search: 'Search people waiting for a matching face',
		noMatch: (typed: string) => `No one matches "${typed}".`,
		/** How many the list holds as the box leaves it, as the list above says its own. */
		count: (people: number) => `${people.toLocaleString()} ${people === 1 ? 'person' : 'people'}.`,
		create: 'Create a person',
		created: (name: string) => `Created ${name}.`,
		joined: (name: string) => `Added the faces to ${name}.`,
		open: 'Open',
		remove: 'Remove',
		removeTitle: (name: string) => `Remove ${name}?`,
		removeConsequence:
			"Sift deletes this person's facial fingerprints and stops looking for this person. Nothing in your library changes.",
		couldNotCreate: "Couldn't create that person.",
		couldNotRemove: "Couldn't remove that person."
	},
	/** The files taken in, each with its Remove. */
	installed: {
		label: 'Facial fingerprints files you imported',
		/** What removing a file takes out, as the row under its name says it. */
		holds: fileHolds,
		/** Where a file named nothing. */
		unnamed: 'A facial fingerprints file',
		remove: 'Remove',
		removeTitle: (name: string) => `Remove ${name}?`,
		/** What goes, then what stays: the People it created, and the way back. */
		removeConsequence: (faces: number, waiting: number) => {
			const went = [
				faces > 0
					? `the ${faces.toLocaleString()} ${faces === 1 ? 'face' : 'faces'} this file added to People`
					: '',
				waiting > 0
					? `the ${waiting.toLocaleString()} ${waiting === 1 ? 'person' : 'people'} from this file still waiting for a matching face`
					: ''
			].filter(Boolean);
			const what = went.length
				? `Removing the file also removes ${went.join(' and ')}.`
				: 'Nothing else is removed with the file.';
			return `${what} People created from the file stay, and you can undo the removal in App History.`;
		},
		removed: (name: string) => `Removed ${name}.`,
		couldNotRemove: "Couldn't remove that file."
	},
	/* Facial fingerprints files somebody publishes at an address, asked once a day. */
	subscriptions: {
		label: 'Facial fingerprints files you subscribe to',
		subscribe: 'Subscribe to a facial fingerprints file',
		subscribeHelp:
			'Enter the https address of a file another Sift library publishes, so Sift recognizes its people here.',
		subscribeMore:
			'Subscribing adds no files to your library. Once a day, Sift checks the address for a newer file and sends nothing about your library.',
		name: 'Name',
		address: 'Address',
		action: 'Subscribe',
		busy: 'Subscribing\u2026',
		/* Said while recognition is off: the switch's registered name goes between, as a link. */
		off: ['Sift checks these addresses only while ', ' is on.'] as const,
		needsBoth: 'Give the subscription a name and an https address.',
		checkNeedsSwitch: (label: string) => `Turn on ${label} to check an address.`,
		/** Where it comes from and what it holds: "faces.example \u00b7 12 people". */
		holds: (host: string, people: number) =>
			`${host} \u00b7 ${counted(people)} ${people === 1 ? 'person' : 'people'}`,
		/** What the last check did, and when. */
		said: (outcome: 'unchanged' | 'updated' | 'refused' | null, fresh: number, when: string) =>
			outcome === null
				? 'Not checked yet'
				: outcome === 'updated'
					? `Imported a newer file with ${counted(fresh)} ${fresh === 1 ? 'new person' : 'new people'}, checked ${when}`
					: `Up to date, checked ${when}`,
		/** After the reason a check failed: what it had stays. */
		kept: (people: number) =>
			people > 0
				? `Sift kept the ${counted(people)} ${people === 1 ? 'person' : 'people'} from this subscription's last file.`
				: '',
		paused: 'Paused',
		pause: 'Pause',
		resume: 'Resume',
		checkNow: 'Check now',
		checking: (name: string) => `Checking ${name}.`,
		remove: 'Remove',
		removeTitle: (name: string) => `Remove the subscription to ${name}?`,
		/** Kept, or taken out with what the file brought, as the switch under it says. */
		removeConsequence: (also: boolean) =>
			also
				? "Sift stops checking the subscription's address and removes the faces and people the subscription added."
				: "Sift stops checking the subscription's address, and the people the subscription added stay.",
		/** The switch that takes out what it brought too, with the counts the file's own Remove says. */
		alsoRemove: (faces: number, waiting: number) =>
			`Also remove what this subscription added: ${fileHolds(faces, waiting)}`,
		removeBoth: 'Remove both',
		removed: (name: string) => `Removed the subscription to ${name}.`,
		couldNot: "Couldn't change that subscription.",
		couldNotRead: "Couldn't read your subscriptions.",
		noun: 'subscriptions'
	},
	/** The mark on a person Sift created from facial fingerprints, naming the file or folder. */
	fromFingerprints: (source: string) => `Created from facial fingerprints in ${source}`,
	groups: {
		device: 'Device and models',
		finding: 'Finding faces'
	},
	regroup: {
		label: 'Group faces again',
		help: 'Regroup every unnamed face with the settings on this page, keeping named faces and discarded groups as they are.',
		action: 'Run now',
		busy: 'Running\u2026',
		started: 'Grouping faces again. The new groups appear in Organize shortly.',
		failed: "Couldn't group the faces again"
	},
	starters: {
		label: (people: number) =>
			`Add starter pictures for ${people.toLocaleString()} ${people === 1 ? 'person' : 'people'}`,
		help: 'Help Sift recognize People with no confirmed faces yet, using up to five stash-box pictures of each person.',
		/* Folded under More about this: how the starters behave once they are there. */
		more: "Sift uses stash-box pictures that show one clear face, only for People linked to a stash-box. Each picture is checked the way a picture in an imported folder is. A face that looks like the person waits under Needs your input, because Sift never names a face from a starter picture without you. Sift stops using the starter pictures once you confirm one of the person's faces, or answer No about one.",
		none: "Nobody linked to a stash-box that's turned on is waiting for starter pictures.",
		action: 'Add',
		started: (people: number) =>
			`Adding starter pictures for ${people.toLocaleString()} ${people === 1 ? 'person' : 'people'}. Activity shows the task.`,
		failed: "Couldn't add the starter pictures"
	},
	/** How long a scan of every file still has to go: Activity's Time left for faces. */
	timeLeft: sayLeft,
	rescan: {
		label: 'Identify all files again',
		help: 'Look for faces in every file again when the results look wrong, not just out of date.',
		more: 'Every file is identified again, whatever settings it was identified with before. The scan takes as long as the first one did.',
		action: 'Identify'
	}
} as const;

/** Where recognition stands, in one line under its switch, every number the server's. */
export function facesStatus(
	feature: FaceSettings | null,
	enabled: boolean,
	device: string
): string | null {
	if (feature === null) return null;
	if (!enabled) return COPY.status.off;
	if (feature.device_problem) return COPY.status.notRunning(feature.device_problem);
	if (!feature.ready) return COPY.status.notReady;
	const parts: string[] = [
		feature.device_checking ? COPY.status.checking : COPY.status.ready(device)
	];
	const never = feature.never_scanned ?? 0;
	const unread = feature.unread_files;
	/* No figure yet while the library's kept counts are built, so none is said as nought. */
	if (feature.counted === false) parts.push(`${COUNTING_THE_LIBRARY}.`);
	else if (never > 0) parts.push(COPY.status.never(never, unread));
	else if (unread > 0) parts.push(COPY.status.unread(unread));
	if ((feature.scanned_under_older_rules ?? 0) > 0)
		parts.push(COPY.status.older(feature.scanned_under_older_rules ?? 0));
	if (feature.last_run_at) {
		/* The one moment on the wire in milliseconds; every other is seconds. */
		const said = onRecord(feature.last_run_at / 1000, { inline: true });
		parts.push(
			feature.last_run_canceled === true ? COPY.status.lastCanceled(said) : COPY.status.last(said)
		);
	}
	return parts.join(' ');
}

export const SEARCHABLE: Searchable[] = [
	{
		...RECOGNIZE_FACES,
		key: 'faces.scan',
		section: 'faces',
		keywords: 'identify recognition faces people scan start find who'
	},
	{
		name: COPY.more.label,
		key: 'faces.more',
		section: 'faces',
		help: COPY.more.help,
		keywords: 'device gpu cpu models quality regroup rescan advanced expert'
	},
	/* On the page behind More settings, filed under it: the page claims them, so each opens it
	   and rings its row. */
	{
		name: COPY.regroup.label,
		key: 'faces.regroup',
		section: 'faces',
		page: COPY.more.label,
		help: COPY.regroup.help,
		keywords: 'faces group regroup cluster again unnamed'
	},
	{
		name: COPY.rescan.label,
		key: 'faces.rescan',
		section: 'faces',
		page: COPY.more.label,
		help: COPY.rescan.help,
		keywords: 'faces scan rescan again everything from scratch'
	},
	{
		name: COPY.models.again,
		key: 'faces.models',
		section: 'faces',
		page: COPY.more.label,
		help: COPY.models.againHelp,
		keywords: 'faces models download again fresh copy damaged repair'
	},
	{
		...PEOPLE_KNOWN,
		key: 'faces.people',
		section: 'faces',
		keywords:
			'import people references who recognize confirmed faces learned from starters count list'
	},
	{
		...FACIAL_FINGERPRINTS,
		key: 'faces.packs',
		section: 'faces',
		keywords: 'facial fingerprints pack import export add share people faces zip move'
	},
	{
		...CREATING_FINGERPRINTS,
		key: 'faces.folder',
		section: 'faces',
		keywords: 'folder import people photos subfolder gallery references create facial fingerprints'
	},
	{
		...WAITING_FOR_A_FACE,
		key: 'faces.waiting',
		section: 'faces',
		keywords: 'held waiting facial fingerprints people file folder no match create remove'
	},
	{
		name: 'Add starter pictures from stash-boxes',
		key: 'faces.starters',
		section: 'faces',
		help: COPY.starters.help,
		keywords: 'stash-box stashdb fansdb starter pictures references people recognize cover'
	},
	{
		...DELETE_FACE_DATA,
		key: 'faces.forget',
		section: 'faces',
		keywords: 'reset clear delete forget retrain start over recognition wrong'
	},
	/* Every other name the pane draws, so the search finds each (`check_settings_search_covers_panes.js`). */
	{
		name: COPY.pack.export,
		key: 'faces.pack-export',
		section: 'faces',
		keywords:
			'share export facial fingerprints people recognize file another library exclude pictures'
	},
	{
		name: COPY.pack.pictures,
		key: 'faces.pack-pictures',
		section: 'faces',
		help: COPY.pack.picturesHelp,
		keywords: 'export include face pictures crops model facial fingerprints'
	},
	{
		name: COPY.pack.import,
		key: 'faces.pack-import',
		section: 'faces',
		keywords: 'import add facial fingerprints file people recognize'
	},
	{
		name: COPY.subscriptions.subscribe,
		key: 'faces.subscribe',
		section: 'faces',
		help: COPY.subscriptions.subscribeHelp,
		keywords:
			'subscribe subscription address url link publish publisher daily newer facial fingerprints file'
	},
	{
		name: COPY.folder.import,
		key: 'faces.folder-import',
		section: 'faces',
		keywords: 'import folder photos subfolder per person faces learn'
	},
	{
		name: COPY.sweep.label,
		key: 'faces.sweep',
		section: 'faces',
		keywords: 'scan again every file faces rescan all'
	},
	{
		name: COPY.forget.label,
		section: 'faces',
		keywords: 'face data delete forget remove everything faces'
	},
	{
		name: COPY.models.label,
		section: 'faces',
		keywords: 'models recognition face model download'
	}
];
