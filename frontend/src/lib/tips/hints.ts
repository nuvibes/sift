interface HintWords {
	heading: string;
	sentence: string;
}

export const SMART_SEARCH_HINT: HintWords = {
	heading: 'Smart Search',
	sentence: 'Find files using natural language descriptions'
};

export const LOOP_SAVES =
	'Save the section between your start and end points as a Loop, so you can play it again later.';

export const QUALITY_CHOOSES =
	'Choose a lower resolution if the video keeps buffering, or a higher resolution for better quality.';

export const RANDOM_OPENS = 'Open a random file from your library.';

export function sentenceOf(reason: string): string {
	return /[.!?]$/.test(reason) ? reason : `${reason}.`;
}

export const FILTER_CHIP = 'Filter';

export const SWAP_MODE = {
	heading: 'Swap mode',
	sentence:
		'Select files on any page to add them to a Swap. Your selection stays as you change pages.',
	leaving: 'Press to deselect everything and leave swap mode.'
} as const;

export const MORE_CONTROLS = 'More controls';
