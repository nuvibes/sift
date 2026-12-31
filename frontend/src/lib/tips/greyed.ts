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
	nothingTicked: 'Select at least one item first.',
	taskAtRest: "This task isn't running or waiting.",
	noTaskToRun: 'No tasks are waiting for you to start them.',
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
	noGroups: "There aren't any groups to confirm on this page.",
	noExtraCopies: 'None of the files on this page have extra copies.',
	onlyCopy: 'You only have one copy.',
	noLines: 'There are no lines here to copy.',
	noFilename: "There's no filename here to copy.",
	noOneToExport: "There's nobody to export yet.",
	nothingToDelete: "There's nothing to delete.",
	nothingToGenerate: "There's nothing here to generate again.",
	nothingToAsk: "There aren't any files to look up again.",
	noNamesOnCard: "This card doesn't have a Person or file to remove.",
	cardNotSaved: "You can't save this card as a picture.",
	noCardsToSave: "You can't save these cards as pictures.",
	noNewNames: 'None of the files would get a new name.',

	/* Already so, or at an end. */
	chosenPicture: 'Choose another file to change the picture.',
	isOpenLibrary: 'This library is already open.',
	alwaysInTheApp: 'This is always on in the Sift app.',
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
	sidebarAsStarted: 'The sidebar is already in the default order.',
	settingsStays: 'Settings always stays in the sidebar.',
	largestWall: 'This wall already has the maximum number of cells.',
	onlyCell: 'This is the only cell on the wall.',
	noWall: 'Open a wall in Theater first.',
	groupLeftOut: "Select this file's group first.",
	mixedAnswers: 'These tasks have different schedules.',
	noSavedLayouts: 'Save a wall in Theater to choose it here.',

	/* A task is at work. */
	backupRunning: 'A backup is already being saved.',
	restoreRunning: 'A backup is already being restored.',
	duplicateRunning: 'Sift is already duplicating the library.',
	duplicateOpen: 'Name the duplicate below.',
	importRunning: 'An import from Stash is already running.',
	checkRunning: 'A check is already running.',
	scanRunning: 'A scan for faces is already running.',
	countRunning: 'Sift is already counting.',
	deleteRunning: 'Sift is already deleting these.',
	librariesBusy: 'Sift is already working on your libraries.',

	/* Something else comes first. */
	checkFirst: 'Check the new location first.',
	agreeToMissing: 'Select Continue without the missing files first.',
	folderRefused: "This folder can't change to the new location.",
	oneRefused: "One of these folders can't change to the new location.",
	countFirst: 'Count thumbnails and previews on disk first.',
	noRoom: "There isn't enough free space for these files.",
	fileHidden: 'Unlock Hidden to see this file.',
	secretsLocked: 'Unlock your saved keys, cookies and tunnels first.',
	facesOff: 'Turn on facial recognition first.',
	acoustidOff: 'Turn on Name Songs with AcoustID and save your AcoustID key first.',
	startedByHand: "You can't open another library because you started Sift manually.",
	pictureStands: "You can't skip through a picture.",

	/* Why Smart Search can't be used (`search/why-greyed.ts`); a guest's where a guest can't act. */
	smartSearchOff: 'Turn on Smart Search in Settings first.',
	smartSearchOffForGuests: 'Smart Search is off, and only admins can turn it on.',
	smartSearchHeld: 'Smart Search is off until you restart Sift.',
	smartSearchNoModels: 'Download the Smart Search models in Settings first.',
	smartSearchNoModelsForGuests: "An admin hasn't downloaded the Smart Search models yet.",
	smartSearchDevice: 'Choose another device for Smart Search in Settings first.',
	smartSearchDeviceForGuests: "Smart Search can't run until an admin chooses another device.",
	smartSearchGpuStopped:
		'The GPU stopped responding, so Sift tries Smart Search again in a minute.',
	smartSearchRuntime: "Smart Search couldn't start, so restart Sift to try again.",
	smartSearchUnsupported: "The computer running Sift can't run Smart Search.",
	smartSearchNoAnswer: "Sift couldn't check Smart Search, so reload the page."
} as const;

/** A setting that means something only while another is on, by that setting's name. */
export function needsSetting(label: string): string {
	return `Turn on ${label} first.`;
}
