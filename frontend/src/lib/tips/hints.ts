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
	sentence: 'Finds files by what is in them, with no tags needed.'
};

/** Save as Loop, while both ends are marked; greyed, the control's own label says why. */
export const LOOP_SAVES = 'Keeps the stretch between the two ends you marked as a Loop.';

/** Quality, while there is more than one size; greyed, the control's own label says why. */
export const QUALITY_CHOOSES = 'Chooses the size this file plays at.';

/** Randomize in the player, while something here can open; greyed, its label says why. */
export const RANDOM_OPENS = 'Opens a random file from the whole library.';

/** A greyed control's reason as a sentence: its label, with the stop a sentence needs. */
export function sentenceOf(reason: string): string {
	return /[.!?]$/.test(reason) ? reason : `${reason}.`;
}

/** A filter chip's heading when its filter names no dimension. */
export const FILTER_CHIP = 'Filter';

/** The swap mode button in the Add panel. */
export const SWAP_MODE = {
	heading: 'Swap mode',
	sentence: 'Pick files on any wall to offer them in a swap, and your picks are kept as you move.',
	leaving: 'Press to deselect everything and leave swap mode.'
} as const;

/** The player's tray of further controls. */
export const MORE_CONTROLS = 'More controls';
