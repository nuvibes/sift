// SPDX-License-Identifier: AGPL-3.0-or-later
/* The Faces pane's own words, and its search entries built from the same objects, so a heading
 * on the pane and the result a search finds cannot say two different things. */
import { STILL_CHECKING } from './still-checking';
import type { Searchable } from './search';
import { counted, filesSaid } from '$lib/entity/entity-counts';
import type { FaceSettings } from '$lib/people/faces.svelte';
import { onRecord } from '$lib/shell/when';
import { sayLeft } from '$lib/jobs/family';
import { COUNTING_THE_LIBRARY } from '$lib/jobs/estimating';
import { heldFaces } from '$lib/people/thin-fingerprints';

/** The top of the pane: the switch and the status line. */
const RECOGNIZE_FACES = {
	name: 'Recognize faces',
	help: 'Find the People in your files using facial recognition.'
};

/** Deleting every face and everything learned from them. */
export const DELETE_FACE_DATA = {
	name: 'Delete face data',
	help: "Delete every face Sift found and every facial fingerprint. This doesn't change your files."
};

/** Who Sift can recognize, and the two ways to teach it many people in one go. */
const PEOPLE_KNOWN = {
	name: 'People Sift can recognize',
	help: 'See everyone Sift can recognize, and how many faces Sift learned from.'
};

/* What the table's Faces learned from column counts, folded under the table: every reference but a
   starter, which has its own column. */
const FACES_LEARNED_FROM =
	"Faces learned from is the number of faces Sift uses to recognize someone. It includes faces you named or imported, and after 20 of those, the ones Sift is most confident about. In Organize, point at a face in someone's Recognized tab to see if Sift uses it. Sift can still name faces that are small or blurry, but doesn't learn from them.";

/* The official word for what Sift learns from a face. */
const FACIAL_FINGERPRINTS = {
	name: 'Facial fingerprints',
	help: "Export facial fingerprints of the People in your library, so another Sift library can recognize them. This doesn't include your files."
};

/* The group is named for what it makes; its one row is the folder import, the address kept. */
const CREATING_FINGERPRINTS = {
	name: 'Creating facial fingerprints',
	help: 'Teach Sift to recognize several People at the same time from a folder of photos, with one subfolder for each Person.'
};

/* Held entries no face in the library matches yet: who, how many faces, and from which file. */
const WAITING_FOR_A_FACE = {
	name: 'Waiting for a matching face',
	help: "Create or remove People you imported from a file or folder who haven't matched a face in your library yet."
};

/** The words the pane writes itself, in one place: the status line, the two pages one level in,
 * and the rows on them that are not registered settings. */
/** What removing a file takes out: "42 faces added to People, 3 people waiting for a matching face". */
function fileHolds(faces: number, waiting: number): string {
	return `${faces.toLocaleString()} ${faces === 1 ? 'face' : 'faces'} added to People, ${waiting.toLocaleString()} ${waiting === 1 ? 'Person' : 'People'} waiting for a matching face`;
}

export const COPY = {
	lede: 'Set up facial recognition, and see who Sift can recognize.',
	status: {
		off: 'Off. Sift keeps the faces it already found.',
		notReady: "On, but you haven't downloaded the models yet.",
		notRunning: (problem: string) => `Not running. ${problem}`,
		ready: (device: string) => `Ready. Using ${device}.`,
		checking: STILL_CHECKING,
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
		help: 'Choose the device, models, minimum face quality and time limit for each file, or scan your files again.',
		action: 'Edit'
	},
	models: {
		label: 'Models',
		help: 'Download the facial recognition models, or copy the files to the computer running Sift yourself.',
		download: 'Download the models',
		downloading: 'Downloading\u2026',
		bar: 'Downloading the models',
		again: 'Download the models again',
		/** The press beside that row: the row already names what it downloads. */
		againPress: 'Download',
		againHelp: 'Only do this if a file is damaged.',
		/* Said when a search or a link lands on a row drawn only once the models are here: the
		   press that brings them is rung in its place. */
		notReady: (row: string) =>
			`\u201c${row}\u201d appears after you download the models with \u201cDownload the models\u201d.`,
		size: 'The download is a few hundred megabytes. You can leave this page, and follow or cancel it in Activity. If you cancel it, it continues from where it stopped the next time.',
		couldNotStart:
			"Sift couldn't start the download. Check that the computer running Sift is connected to the internet, or copy the model files to it yourself."
	},
	sweep: {
		label: 'Identifying all files again',
		cancel: 'Cancel scan',
		canceling: 'Canceling\u2026',
		leave:
			'The scan continues if you leave this page. You can follow or cancel it in Activity. If you cancel it, Sift keeps the faces it already found.',
		/* Said when a search or a link lands on the row while no such scan runs: the row is
		   drawn only during one, and the press that starts one is rung in its place. */
		/* The files the scan couldn't read: one named between the two, more counted, then why. */
		couldNotRead: "couldn't be read.",
		couldNotReadMany: (count: number) => `${filesSaid(count)} couldn't be read.`,
		aFile: 'A file',
		showWhich: 'Show which',
		unreadPage: "Files that couldn't be read",
		notRunning:
			'\u201cIdentifying all files again\u201d only appears while Sift is scanning every file again. Use \u201cIdentify all files again\u201d to start.'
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
		noun: 'People'
	},
	pack: {
		/** The line under the export: who the file would carry, recognized and waiting. */
		known: (people: number, waiting = 0) => {
			const more = `${waiting.toLocaleString()} ${waiting === 1 ? 'Person' : 'People'}`;
			if (people === 0) {
				return waiting === 0
					? "Sift can't recognize anyone yet, so there's nothing to export."
					: `Sift can't recognize anyone yet. The file will only include the ${more} waiting for a matching face.`;
			}
			const known = `Sift can recognize ${people.toLocaleString()} ${people === 1 ? 'Person' : 'People'}`;
			if (waiting === 0) return `${known}.`;
			return `${known}, and ${waiting.toLocaleString()} more ${waiting === 1 ? 'is' : 'are'} waiting for a matching face.`;
		},
		/* Said while recognition is off: the switch's registered name goes between, as a link. */
		exportNeedsSwitch: ['Export works while ', ' is on.'] as const,
		couldNotRead: "Sift couldn't read who Sift can recognize. Reload the page to try again.",
		/** Why a person in the Choose People sheet stays out: the marks a swap refuses too. */
		keptOut: (mark: 'local' | 'swap') =>
			mark === 'local'
				? 'Not included because lookups are off'
				: 'Not included because swapping is off',
		/* One row: choosing the file is the press, as with any import. */
		import: 'Import a facial fingerprints file',
		importHelp:
			"Import facial fingerprints from another Sift library so Sift can recognize the same People. This doesn't add anything to your library.",
		importMore: "Importing the same file again doesn't add anything new.",
		importAction: 'Import file',
		export: "Export your library's facial fingerprints",
		exportHelp:
			"Save the facial fingerprints of everyone Sift can recognize to one file. This doesn't include your files.",
		exportAction: 'Export',
		/* The row's press sends everyone; this opens the sheet that chooses, either way round. */
		choose: 'Choose People',
		pickTitle: 'Choose who goes in the export',
		/** The two ways the sheet starts, chosen at its head and remembered for the account. */
		wayLabel: 'Who to include',
		ways: {
			except: 'Include everyone, except the People you select',
			only: 'Include only the People you select'
		},
		/** The line under the title: who is in the file as the sheet opens, and what a tick does. */
		pickSubject: (way: 'except' | 'only', everyone: number) =>
			way === 'except'
				? `All ${everyone.toLocaleString()} ${everyone === 1 ? 'Person is' : 'People are'} included. Deselect anyone you want to leave out.`
				: 'Nobody is included yet. Select everyone you want to include.',
		/** The sheet's own press, saying who the file will carry: one person by name, more counted. */
		pickConfirm: (going: number, only = '1 Person') =>
			going === 1 ? `Export ${only}` : `Export ${going.toLocaleString()} People`,
		pictures: 'Include their face pictures',
		picturesHelp: 'Let Sift libraries with a different facial recognition model use the file too.',
		picturesMore:
			"Facial fingerprints only work with the model that created them. If you leave this off, the file doesn't include any pictures of faces.",
		/** The saved file's name: the library's, what it holds, and the day it was made. */
		fileName: (library: string, day: string) => `${library} facial fingerprints ${day}.zip`,
		notOne: "That isn't a facial fingerprints file.",
		couldNotAdd: "Sift couldn't add the people from that file.",
		couldNotSave: "Sift couldn't save the file.",
		nobodyLeft: "You deselected everyone, so there's nothing to export.",
		/* Said after a file taken in while recognition is off: the People are kept and wait. */
		waitsForSwitch: ["Sift can't recognize anyone until ", ' is on.'] as const,
		busy: 'Importing\u2026'
	},
	folder: {
		/* One row: choosing the folder is the press. */
		import: 'Create facial fingerprints from a folder',
		importHelp:
			'Choose a folder with a subfolder of photos for each Person. Name each subfolder after the Person.',
		importMore:
			"Sift learns the face in each photo, but doesn't add the photo to your library. Importing the same folder again doesn't add anything new.",
		importAction: 'Import folder',
		busy: 'Importing\u2026'
	},
	waiting: {
		/** How many faces, and how many the file said Sift learned from: "4 faces",
		 *  "learned from 3 faces", "64 faces, learned from 210". See `heldFaces`. */
		faces: heldFaces,
		/** Where an entry came from and when: "From Studio Faces, today". */
		from: (source: string, when: string) => `From ${source}, ${when}`,
		none: 'Nobody is waiting for a matching face.',
		/** The box over the list, named for a screen reader; it shows "Type to filter". */
		search: 'Search People waiting for a matching face',
		noMatch: (typed: string) => `No one matches "${typed}".`,
		/** How many the list holds as the box leaves it, as the list above says its own. */
		count: (people: number) => `${people.toLocaleString()} ${people === 1 ? 'Person' : 'People'}.`,
		create: 'Create a Person',
		created: (name: string) => `Created ${name}.`,
		joined: (name: string) => `Added the faces to ${name}.`,
		open: 'Open',
		remove: 'Remove',
		removeTitle: (name: string) => `Remove ${name}?`,
		removeConsequence:
			"This deletes the Person's facial fingerprints, so Sift stops looking for them. It doesn't change your library.",
		couldNotCreate: "Sift couldn't create that Person.",
		couldNotRemove: "Sift couldn't remove that Person."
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
					? `the ${waiting.toLocaleString()} ${waiting === 1 ? 'Person' : 'People'} from this file still waiting for a matching face`
					: ''
			].filter(Boolean);
			const what = went.length
				? `Removing the file also removes ${went.join(' and ')}.`
				: "This doesn't remove anything else.";
			return `${what} This keeps the People created from the file, and you can undo it in App History.`;
		},
		removed: (name: string) => `Removed ${name}.`,
		couldNotRemove: "Sift couldn't remove that file."
	},
	/* Facial fingerprints files somebody publishes at an address, asked once a day. */
	subscriptions: {
		label: 'Facial fingerprints files you subscribe to',
		subscribe: 'Subscribe to a facial fingerprints file',
		subscribeHelp:
			'Enter the https address of a facial fingerprints file that someone publishes online.',
		subscribeMore:
			"Sift checks the address for a new version once a day. This doesn't add files to your library or send anything about it.",
		name: 'Name',
		address: 'Address',
		action: 'Subscribe',
		busy: 'Subscribing\u2026',
		/* Said while recognition is off: the switch's registered name goes between, as a link. */
		off: ['Sift only checks these addresses while ', ' is on.'] as const,
		needsBoth: 'Enter a name and an https address.',
		checkNeedsSwitch: (label: string) => `Turn on ${label} to check an address.`,
		/** Where it comes from and what it holds: "faces.example \u00b7 12 people". */
		holds: (host: string, people: number) =>
			`${host} \u00b7 ${counted(people)} ${people === 1 ? 'Person' : 'People'}`,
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
				? `Sift kept the ${counted(people)} ${people === 1 ? 'Person' : 'People'} from this subscription's last file.`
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
				? 'Sift stops checking the address, and removes the faces and People from this subscription.'
				: 'Sift stops checking the address, but keeps the People from this subscription.',
		/** The switch that takes out what it brought too, with the counts the file's own Remove says. */
		alsoRemove: (faces: number, waiting: number) =>
			`Also remove what this subscription added: ${fileHolds(faces, waiting)}`,
		removeBoth: 'Remove both',
		removed: (name: string) => `Removed the subscription to ${name}.`,
		couldNot: "Sift couldn't change that subscription.",
		couldNotRead: "Sift couldn't load your subscriptions.",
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
		help: "Group every unnamed face again using your current settings. This doesn't change named faces or discarded groups.",
		action: 'Run now',
		busy: 'Running\u2026',
		started: 'Grouping faces again. The new groups appear in Organize soon.',
		failed: "Sift couldn't group the faces again"
	},
	starters: {
		label: (people: number) =>
			`Add starter pictures for ${people.toLocaleString()} ${people === 1 ? 'Person' : 'People'}`,
		help: "Use up to five stash-box pictures of each Person to help Sift recognize People it hasn't learned any faces for.",
		/* Folded under More about this: how the starters behave once they are there. */
		more: 'Sift only uses pictures with one clear face, for People linked to a stash-box. Matches appear in Needs your input, because Sift never names a face from a starter picture without asking you. Sift stops using the starter pictures after you answer.',
		none: 'Everyone linked to a stash-box already has starter pictures or faces Sift learned from.',
		action: 'Add',
		started: (people: number) =>
			`Adding starter pictures for ${people.toLocaleString()} ${people === 1 ? 'Person' : 'People'}. You can follow it in Activity.`,
		failed: "Sift couldn't add the starter pictures"
	},
	/** How long a scan of every file still has to go: Activity's Time left for faces. */
	timeLeft: sayLeft,
	rescan: {
		label: 'Identify all files again',
		help: 'Scan every file for faces again. Use this if the results are wrong.',
		more: 'This scans every file again, no matter which settings Sift used before. It takes as long as the first scan.',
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
