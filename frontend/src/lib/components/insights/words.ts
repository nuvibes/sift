/* Words only the screen has, around the server's sentences, in one place for the vocabulary gate
 * and the tests. */
import type { Span } from '$lib/components/insights/period';

export const INSIGHTS_WORDS = {
	/** The rail row and the screen's heading. */
	title: 'Insights',
	/** "this device" is Sift's word for the machine it runs on. */
	headLine: 'Insights into how you use Sift.',
	/** What the row of tabs is, for anybody who cannot see that the words belong together. */
	periods: 'Which period to show',
	/** The arrows either side of the tabs: the period before this one, and the one after. */
	earlier: 'Earlier',
	later: 'Later',
	failed: "Sift couldn't load Insights. Try again in a moment.",
	/** Beside a figure while the vault is open: how much of it is hidden things. */
	hidden: 'Hidden',
	recaps: 'Recaps',
	/** What the time by kind adds up to, for the key under the By kind bar. */
	byKind: 'Time viewed, by kind',
	/** The press beside a figure, and the heading of what it opens. */
	defines: 'What counts'
} as const;

/** The press opening this period's recap deck, and what it says where there is none. */
export const DECK_WORDS: Record<
	'day' | 'week' | 'month' | 'year',
	{ see: string; today?: string; none: string }
> = {
	day: {
		see: "See this day's recap",
		today: "See today's recap",
		none: 'No recap for this day yet. Sift creates one the next morning if you had at least ten views.'
	},
	week: {
		see: "See this week's recap",
		none: 'No recap for this week yet. Sift creates one the day after the week ends if you had at least ten views.'
	},
	month: {
		see: "See this month's recap",
		none: 'No recap for this month yet. Sift creates one the day after the month ends if you had at least ten views.'
	},
	year: {
		see: "See this year's recap",
		none: 'No recap for this year yet. Sift creates one the day after the year ends if you had at least ten views.'
	}
};

/** Words of the Stats view; the figures and names in its tables are the server's. */
export const STATS_WORDS = {
	title: 'Stats',
	headLine: 'The data behind every tile on Insights. Copy a table to paste it into a spreadsheet.',
	/** The index down the side: what it is, and each entry's count. */
	index: 'Stats sections',
	tables: (count: number) => (count === 1 ? '1 table' : `${count} tables`),
	/** Each family's heading, in the board's order. */
	families: {
		viewing: 'Viewing',
		people: 'People',
		sites: 'Sites',
		organizing: 'Organizing',
		theater: 'Theater',
		downloads: 'Library',
		alongside: 'Alongside'
	},
	/** The caption over a block's figures, and the heading of each column. */
	figures: 'Figures',
	what: 'What',
	figure: 'Figure',
	trend: 'Trend',
	defines: 'What counts',
	/** The captions over a chart's table and a calendar's. */
	bars: 'Each bar',
	days: 'Each day',
	/** The caption over one whole split by kind. */
	kinds: 'Each kind',
	/** The heading over a list's names. */
	name: 'Name',
	copy: 'Copy',
	copyLabel: 'Copy this table',
	copied: 'Copied',
	copyFailed: "Sift couldn't copy that table"
} as const;

/** The board's own words: a tile's title where no block names it, and what its press opens. */
export const BOARD_WORDS = {
	/** The headline tile's title: the period it is the line of. */
	headline: {
		day: 'Your day',
		week: 'Your week',
		month: 'Your month',
		year: 'Your year',
		all: 'All time'
	} satisfies Record<Span, string>,
	/** The time viewed tile's title: what each of its bars is. */
	bars: {
		day: 'Hour by hour',
		week: 'Day by day',
		month: 'Day by day',
		year: 'Month by month',
		all: 'Month by month'
	} satisfies Record<Span, string>,
	/** The days tile's title: the period's days as a calendar of squares. */
	days: 'Calendar',
	/** A first-screen list the period has no rows for: its title and its one line. */
	none: {
		people: { title: 'People', says: "The files you viewed don't have any People." },
		sites: { title: 'Sites', says: "The files you viewed don't have any Sites." }
	},
	/** The keyboard's way into a tile's table on Stats. */
	open: (title: string) => `${title} in Stats`
} as const;

/** What each period tab says. */
export const PERIOD_WORDS: Record<Span, string> = {
	all: 'All',
	day: 'Day',
	week: 'Week',
	month: 'Month',
	year: 'Year'
};

/** Each kind in a chart's key, in the server's statements' words; `all` is an unsplit bar. */
export const KIND_WORDS: Record<string, string> = {
	video: 'Videos',
	image: 'Pictures',
	gif: 'GIFs',
	theater: 'Theater',
	all: 'Viewed',
	added: 'Imported',
	/* The kinds of device a visit to Sift was on, as Settings > Profile names them. */
	app: 'Sift app',
	computer: 'Computer',
	phone: 'Phone',
	tablet: 'Tablet',
	remote: 'Remote'
};
