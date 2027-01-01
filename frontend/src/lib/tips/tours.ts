import type { IconName } from '$lib/design/icons';
import type { TipSide } from '$lib/components/common/tip-place';
import { swapMode } from '$lib/swap/mode.svelte';

export type TourId = 'tour.first_run' | 'tour.guest' | 'tour.first_swap' | 'tour.theater';

export interface TourStep {
	at: string;
	mark: IconName;
	heading: string;
	sentence: string;
	placement?: TipSide;
}

export interface Tour {
	id: TourId;
	name: string;
	who: 'admin' | 'guest';
	page: string;
	on: boolean;
	pageOffers?: true;
	opens?: () => void;
	steps: readonly TourStep[];
}

export const TOURS: readonly Tour[] = [
	{
		id: 'tour.first_run',
		name: 'A quick look at Sift',
		who: 'admin',
		page: '/browse',
		on: true,
		pageOffers: true,
		steps: [
			{
				at: 'add',
				mark: 'add',
				heading: 'Add files here',
				sentence: "Choose a folder to import its files. Sift doesn't move them."
			},
			{
				at: 'rail-settings',
				mark: 'calendar_clock',
				heading: 'Library tasks',
				sentence: 'See what Sift is working on in Settings > Tasks and Activity.',
				placement: 'right'
			},
			{
				at: 'search',
				mark: 'search',
				heading: 'Smart Search',
				sentence: 'Find files using natural language descriptions.'
			},
			{
				at: 'filter',
				mark: 'filter_alt',
				heading: 'Save a filter',
				sentence: 'Save the filters you use most, and choose which ones apply when you open a page.'
			}
		]
	},
	{
		id: 'tour.guest',
		name: 'Using Sift as a guest',
		who: 'guest',
		page: '/browse',
		on: true,
		steps: [
			{
				at: 'search',
				mark: 'search',
				heading: 'Search',
				sentence: 'Search for a name, a Tag or a description of the file.'
			},
			{
				at: 'filter',
				mark: 'filter_alt',
				heading: 'Filters',
				sentence: 'Filter your files by People, Tags and more, and save the filters you use most.'
			},
			{
				at: 'preview',
				mark: 'autoplay',
				heading: 'Preview on hover',
				sentence: 'Choose whether files play a short preview when you point at them.'
			}
		]
	},
	{
		id: 'tour.first_swap',
		name: 'Your first Swap',
		who: 'admin',
		page: '/browse',
		on: true,
		pageOffers: true,
		opens: () => swapMode.review(),
		steps: [
			{
				at: 'swap-tunnel',
				mark: 'hub',
				heading: 'Choose a tunnel',
				sentence: 'Select a tunnel for your Swap, or add one in Settings > Sites and Tunnels first.'
			},
			{
				at: 'swap-start',
				mark: 'play_arrow',
				heading: 'Start',
				sentence:
					'Click Start to get a token, and send it to the other person. After they join, you both compare a code before you share anything.'
			}
		]
	},
	{
		id: 'tour.theater',
		name: 'Theater',
		who: 'admin',
		page: '/theater',
		on: true,
		pageOffers: true,
		steps: [
			{
				at: 'theater-start',
				mark: 'interactive_space',
				heading: 'Start the wall',
				sentence: 'Play random files, files you selected or a Saved Layout.'
			},
			{
				at: 'theater-bar',
				mark: 'casino',
				heading: "A cell's controls",
				sentence: 'Use this bar, or right-click a cell for more options.',
				placement: 'top'
			},
			{
				at: 'theater-all',
				mark: 'grid_view',
				heading: 'All cells',
				sentence: 'Click All or press Ctrl + A to control every cell.',
				placement: 'top'
			},
			{
				at: 'theater-bar',
				mark: 'keyboard',
				heading: 'Number keys',
				sentence: "Press a cell's number to control it. Point at a cell to see its number.",
				placement: 'top'
			},
			{
				at: 'filter',
				mark: 'filter_alt',
				heading: 'What plays',
				sentence: 'Open the filter panel to change what one cell or every cell plays.'
			}
		]
	}
];

export function tourOf(id: TourId): Tour {
	const found = TOURS.find((one) => one.id === id);
	if (!found) throw new Error(`no tour named ${id}`);
	return found;
}

export function shellOffers(who: Tour['who'], page: string): TourId[] {
	return TOURS.filter(
		(tour) => tour.on && !tour.pageOffers && tour.who === who && tour.page === page
	).map((tour) => tour.id);
}

interface LibraryAsked {
	loading: boolean;
	failed: string | null;
	canManage: boolean;
	roots: readonly unknown[];
	hiddenLeftOut?: boolean;
}

export function isNewLibrary(library: LibraryAsked): boolean {
	return (
		!library.loading &&
		library.failed === null &&
		library.canManage &&
		library.roots.length === 0 &&
		!library.hiddenLeftOut
	);
}

export function standsAside(state: { asset?: string; settings?: string }): boolean {
	return state.asset !== undefined || state.settings !== undefined;
}
