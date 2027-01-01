import type { Span } from '$lib/components/insights/period';

export const INSIGHTS_WORDS = {
	title: 'Insights',
	headLine: 'Insights into how you use Sift.',
	periods: 'Which period to show',
	earlier: 'Earlier',
	later: 'Later',
	failed: "Sift couldn't load Insights. Try again in a moment.",
	hidden: 'Hidden',
	recaps: 'Recaps',
	byKind: 'Time viewed, by kind',
	defines: 'What counts'
} as const;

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

export const STATS_WORDS = {
	title: 'Stats',
	headLine: 'The data behind every tile on Insights. Copy a table to paste it into a spreadsheet.',
	index: 'Stats sections',
	tables: (count: number) => (count === 1 ? '1 table' : `${count} tables`),
	families: {
		viewing: 'Viewing',
		people: 'People',
		sites: 'Sites',
		organizing: 'Organizing',
		theater: 'Theater',
		downloads: 'Library',
		alongside: 'Alongside'
	},
	figures: 'Figures',
	what: 'What',
	figure: 'Figure',
	trend: 'Trend',
	defines: 'What counts',
	bars: 'Each bar',
	days: 'Each day',
	kinds: 'Each kind',
	name: 'Name',
	copy: 'Copy',
	copyLabel: 'Copy this table',
	copied: 'Copied',
	copyFailed: "Sift couldn't copy that table"
} as const;

export const BOARD_WORDS = {
	headline: {
		day: 'Your day',
		week: 'Your week',
		month: 'Your month',
		year: 'Your year',
		all: 'All time'
	} satisfies Record<Span, string>,
	bars: {
		day: 'Hour by hour',
		week: 'Day by day',
		month: 'Day by day',
		year: 'Month by month',
		all: 'Month by month'
	} satisfies Record<Span, string>,
	days: 'Calendar',
	none: {
		people: { title: 'People', says: "The files you viewed don't have any People." },
		sites: { title: 'Sites', says: "The files you viewed don't have any Sites." }
	},
	open: (title: string) => `${title} in Stats`
} as const;

export const PERIOD_WORDS: Record<Span, string> = {
	all: 'All',
	day: 'Day',
	week: 'Week',
	month: 'Month',
	year: 'Year'
};

export const KIND_WORDS: Record<string, string> = {
	video: 'Videos',
	image: 'Pictures',
	gif: 'GIFs',
	theater: 'Theater',
	all: 'Viewed',
	added: 'Imported',
	app: 'Sift app',
	computer: 'Computer',
	phone: 'Phone',
	tablet: 'Tablet',
	remote: 'Remote'
};
