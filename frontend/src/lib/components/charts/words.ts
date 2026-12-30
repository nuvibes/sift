/*
 * The words the chart primitives draw around a figure: a table's headings, the top of a scale,
 * a heat-map's key. The figures themselves, and what each series is called, are the caller's.
 */

export const CHART_WORDS = {
	/** The column naming the mark: a day, a month, an hour. */
	when: 'When',
	/** The column numbering a ranked list's rows. */
	rank: 'Rank',
	/** The top of a scale: the tallest mark's figure. */
	top: 'Most',
	/** After the mark that is still counting: today, or this month. */
	soFar: 'so far',
	/** Either end of a heat-map's key. */
	less: 'Less',
	more: 'More'
} as const;
