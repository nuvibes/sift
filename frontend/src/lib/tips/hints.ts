/*
 * The words of the Hints placed on screens that keep no copy module of their own: a heading (the
 * thing's own name on screen) and one sentence (what it is, or why it is so).
 */

interface HintWords {
	heading: string;
	sentence: string;
}

/** The glyph in the search field that turns Smart Search on. */
export const SMART_SEARCH_HINT: HintWords = {
	heading: 'Smart Search',
	sentence: 'Find files using natural language descriptions'
};

/** Save as Loop, while both ends are marked; greyed, the control's own label says why. */
export const LOOP_SAVES =
	'Save the section between your start and end points as a Loop, so you can play it again later.';

/** Quality, while there is more than one size; greyed, the control's own label says why. */
export const QUALITY_CHOOSES =
	'Choose a lower resolution if the video keeps buffering, or a higher resolution for better quality.';

/** Randomize in the player, while something here can open; greyed, its label says why. */
export const RANDOM_OPENS = 'Open a random file from your library.';

/** A greyed control's reason as a sentence: its label, with the stop a sentence needs. */
export function sentenceOf(reason: string): string {
	return /[.!?]$/.test(reason) ? reason : `${reason}.`;
}

/** A filter chip's heading when its filter names no dimension. */
export const FILTER_CHIP = 'Filter';

/** The swap mode button in the Add panel. */
export const SWAP_MODE = {
	heading: 'Swap mode',
	sentence:
		'Select files on any page to add them to a Swap. Your selection stays as you change pages.',
	leaving: 'Press to deselect everything and leave swap mode.'
} as const;

/** The player's tray of further controls. */
export const MORE_CONTROLS = 'More controls';
