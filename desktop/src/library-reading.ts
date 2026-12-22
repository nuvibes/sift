/* What a library's reading says before one is opened, and the machine's own pickers for one. */

import { dialog } from 'electron';

import { backUpLibrary, inspectLibrary, type LibraryReport } from './libraries';
import { log } from './log';
import type { DataLocations } from './paths';

/** The machine's own file dialog, filtered to Sift's databases, or null when closed. */
export async function pickDatabaseFile(): Promise<string | null> {
	const picked = await dialog.showOpenDialog({
		title: 'Choose a Sift database',
		properties: ['openFile', 'dontAddToRecent'],
		filters: [{ name: 'Sift database', extensions: ['sqlite3'] }],
		buttonLabel: 'Open'
	});
	const chosen = picked.filePaths[0];
	if (picked.canceled || chosen === undefined) return null;
	return chosen;
}

/* What each reading of a CHOSEN FILE says, or undefined to carry on: no "new" or "gone" readings for
 * a file just picked, and `newer` is the folder's own sentence. */
export function refusalForFile(report: LibraryReport): string | undefined {
	const verdict = report.verdict;
	if (verdict === 'current' || verdict === 'older') return undefined;
	if (verdict === 'newer') return NEWER_REFUSAL;
	if (verdict === 'empty')
		return 'The file you chose has no Sift library in it. Choose another file.';
	if (verdict === 'unreadable') {
		return (
			report.detail ||
			"This version of Sift can't read the file you chose as a Sift library. Choose another file."
		);
	}
	return "Sift couldn't read the file you chose to see what's in it.";
}

const NEWER_REFUSAL =
	'A newer version of Sift last opened that library, and nothing in the library was changed. Update Sift, then open the library again.';

/* An older library asked for from another computer: its upgrade dialog is on this screen. */
export const OLDER_FROM_AFAR =
	'An older Sift last opened that library, so opening the library now upgrades it. Open the library in the Sift app on the computer running Sift, which asks you first.';

/** Whether the target's schema lets it be opened, asking first where the answer is a decision:
 * `undefined` carries on, a string is the sentence to show, null is somebody saying no. */
export async function settleSchema(
	target: DataLocations,
	mustBeThere: boolean,
	agreed = false,
	fromAfar = false
): Promise<string | null | undefined> {
	const report = await inspectLibrary(target);
	if (report.verdict === 'empty') {
		/* Empty is NEW when just pointed at, and GONE when this copy opened it before. */
		return mustBeThere
			? "Sift can't find that library any more. If the library is on a drive or a network share, check that the drive or share is connected."
			: undefined;
	}
	if (report.verdict === 'current') return undefined;
	if (report.verdict === 'newer') return NEWER_REFUSAL;
	/* The reading's own sentence where it has one: it says how to open an older library. */
	if (report.verdict === 'unreadable') {
		return (
			report.detail ||
			"There's no Sift library in that folder that this version of Sift can read. Choose another folder."
		);
	}
	if (report.verdict === 'unknown') {
		return "Sift couldn't read that folder to see what's in it.";
	}
	if (fromAfar) return OLDER_FROM_AFAR;

	const UPGRADE = 0;
	const chosen = agreed
		? { response: UPGRADE }
		: await dialog.showMessageBox({
				type: 'warning',
				title: 'Open this library?',
				message: 'This library was last opened by an older Sift.',
				detail:
					"Opening the library upgrades it, and the older Sift can't open the library afterwards. Sift backs up the library first.",
				buttons: ['Upgrade and open', 'Cancel'],
				defaultId: UPGRADE,
				cancelId: 1,
				noLink: true
			});
	if (chosen.response !== UPGRADE) return null;

	const copy = await backUpLibrary(target);
	/* A REFUSAL, not a warning: an upgrade promised a way back. */
	if (copy === null) {
		return "Sift couldn't back up that library, so Sift didn't open the library.";
	}
	log.info('library.backed_up', { copy });
	return undefined;
}
