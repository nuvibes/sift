/*
 * Why a control is greyed. A reason goes in the Hint around the control, and the same reason is
 * the same sentence on every screen; a press in flight has no reason, and is `momentary`.
 */

/**
 * Greyed only while a press on this screen is being answered, so there is nothing to explain:
 * `disabled={momentary(saving)}`. Read by name in `scripts/lib/tips.js`.
 */
export function momentary(inFlight: boolean): boolean {
	return inFlight;
}

/** The reasons, one sentence each. */
export const GREYED = {
	/* Nothing to act on yet. */
	nothingSelected: 'Select at least one first.',
	nothingTicked: 'Tick at least one first.',
	taskAtRest: 'Nothing of this task is running or waiting.',
	noTaskToRun: 'No task has work waiting for a press.',
	allPaused: 'All tasks are paused already.',
	pausedFirst: 'All tasks are paused, so resume them first.',
	nonePaused: 'No task is paused.',
	noRuns: 'No tasks are running or waiting.',
	allSelected: 'You already have everything selected.',
	noName: 'Enter a name first.',
	noNameOrAddress: 'Enter a name and an address first.',
	noUsername: 'Enter a username first.',
	sameUsername: 'Enter a different username first.',
	noPassword: 'Enter your password first.',
	noPin: 'Enter your PIN first.',
	shortPin: 'Enter all six digits of the PIN first.',
	noCode: 'Enter the code from your authenticator app first.',
	noKey: 'Enter a key first.',
	noId: 'Enter an ID first.',
	emptyBoxes: 'Fill in every box first.',
	weakPassword: 'Choose a password that meets every rule first.',
	noFolder: 'Choose a folder first.',
	noFile: 'Choose a file first.',
	noCookies: 'Choose or paste a cookies file first.',
	badCookies: 'Choose a cookies file Sift can read first.',
	noPlaces: 'Choose the old location and the new location first.',
	noKeeper: 'Choose which one to keep first.',

	/* Nothing here for the press to do. */
	noFaces: 'There are no faces here.',
	noGroups: "There's no group on this page to confirm.",
	noExtraCopies: 'No file on this page has an extra copy.',
	onlyCopy: 'This is the only copy.',
	noLines: 'There are no lines here to copy.',
	noFilename: "There's no file name here to copy.",
	noOneToExport: "There's no one to export yet.",
	nothingToDelete: "There's nothing here to delete.",
	nothingToGenerate: "There's nothing here to generate again.",
	nothingToAsk: 'No file is waiting to be asked about again.',
	noNamesOnCard: 'This card names no person or file to remove.',
	cardNotSaved: "This card can't be saved as a picture.",
	noCardsToSave: "You can't save any card here as a picture.",
	noNewNames: 'No file would get a new name.',

	/* Already so, or at an end. */
	chosenPicture: 'Choose another file to change the picture.',
	isOpenLibrary: 'This library is already open.',
	alwaysInTheApp: "This is always on in Sift's app.",
	isFirst: 'This is already first.',
	isLast: 'This is already last.',
	firstPage: 'This is the first page.',
	lastPage: 'This is the last page.',
	firstCard: "You're on the first card.",
	lastCard: "You're on the last card.",
	firstFilters: "You're at the first filters.",
	lastFilters: "You're at the last filters.",
	reachesToday: "You're already looking at today.",
	noPageBack: "There's no page to go back to.",
	noPageForward: "There's no page to go forward to.",
	counterAtZero: 'The O counter is already at 0.',
	sidebarAsStarted: 'The sidebar is already in the order Sift started with.',
	settingsStays: 'Settings always stays in the sidebar.',
	largestWall: 'This wall already has as many cells as it can.',
	onlyCell: 'This is the only cell on the wall.',
	noWall: 'Open a wall in Theater first.',
	groupLeftOut: "Tick this file's group first.",
	mixedAnswers: 'These tasks run at different times now.',
	noSavedLayouts: 'Save a wall in Theater to choose it here.',

	/* A task is at work. */
	backupRunning: 'A backup is already being saved.',
	restoreRunning: 'A backup is already being restored.',
	duplicateRunning: 'A duplicate is already being created.',
	duplicateOpen: 'Name the duplicate below.',
	importRunning: 'An import from Stash is already running.',
	checkRunning: 'A check is already running.',
	scanRunning: 'A scan for faces is already running.',
	countRunning: 'Sift is already counting.',
	deleteRunning: 'Sift is already deleting these.',
	librariesBusy: 'Sift is already working on your libraries.',

	/* Something else comes first. */
	checkFirst: 'Check the new location first.',
	agreeToMissing: 'Tick Go on without the missing files first.',
	folderRefused: "This folder can't change to the new location.",
	oneRefused: "One of these folders can't change to the new location.",
	countFirst: 'Count thumbnails and previews on disk first.',
	noRoom: "There isn't enough free space for these files.",
	fileHidden: 'Unlock Hidden to see this file.',
	secretsLocked: 'Unlock your saved keys, cookies and tunnels first.',
	facesOff: 'Turn on face recognition first.',
	acoustidOff: 'Turn on Name songs with AcoustID and save your AcoustID key first.',
	startedByHand: "This copy of Sift was started by hand, so it can't open another library.",
	pictureStands: 'A picture has no seconds to move through.',

	/* Why Smart Search can't be used (`search/why-greyed.ts`); a guest's where a guest can't act. */
	smartSearchOff: 'Turn on Smart Search in Settings first.',
	smartSearchOffForGuests:
		'Smart Search is turned off, and only an admin can turn on Smart Search.',
	smartSearchHeld: 'Smart Search is off until Sift restarts.',
	smartSearchNoModels: 'Download the Smart Search models in Settings first.',
	smartSearchNoModelsForGuests: "An admin hasn't downloaded the Smart Search models yet.",
	smartSearchDevice: 'Choose another device for Smart Search in Settings first.',
	smartSearchDeviceForGuests: "Smart Search can't run until an admin chooses another device.",
	smartSearchGpuStopped: 'The GPU stopped answering, so Sift tries Smart Search again in a minute.',
	smartSearchRuntime: "Smart Search couldn't start and can't run until Sift restarts.",
	smartSearchUnsupported: "The computer running Sift can't run Smart Search.",
	smartSearchNoAnswer: "Reload the page first, because Sift couldn't check Smart Search."
} as const;

/** A setting that means something only while another is on, by that setting's name. */
export function needsSetting(label: string): string {
	return `Turn on ${label} first.`;
}
