/*
 * Insights answers for the fit spec: one per period carrying every tile the board draws for it,
 * at its longest (five-row lists, long names, the widest figures), and one day below every floor.
 * Typed against the wire, so an answer the server could not send does not compile.
 */
import type { components } from '../src/lib/api/schema';

type Schemas = components['schemas'];
type Page = Schemas['InsightsPage'];
type Block = Schemas['InsightsBlock'];
type Piece = Schemas['HistoryPiece'];
type Figure = Schemas['Figure'];
type Row = Schemas['NamedRow'];
type Chart = Schemas['Chart'];
type Unit = Figure['unit'];
type Period = Page['period'];

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

function piece(text: string, kind: string | null = null, id: string | null = null): Piece {
	return { text, kind, id, href: null, gone: false, rest: [], lead: '' };
}

const line = (...parts: (string | Piece)[]): Piece[] =>
	parts.map((part) => (typeof part === 'string' ? piece(part) : part));

function figure(label: string, value: number, unit: Unit, said: string, defines = true): Figure {
	return {
		label,
		value,
		unit,
		said,
		hidden_said: '',
		hidden_part: 0,
		trend: [],
		caption: [],
		defines: defines ? line(`What ${label.toLowerCase()} counts, in one sentence.`) : []
	};
}

let rowsMade = 0;

function row(
	text: string,
	kind: string | null,
	cover: string | null,
	value: number,
	said: string,
	unit: Unit = 'ms'
): Row {
	return {
		piece: piece(text, kind, kind ? `${kind}-${(rowsMade += 1)}` : null),
		value,
		unit,
		said,
		cover
	};
}

function block(id: string, title: string, over: Partial<Block> = {}): Block {
	return {
		id,
		title,
		floor_reached: true,
		statements: [],
		figures: [],
		chart: null,
		calendar: null,
		lists: [],
		notes: [],
		voices: [],
		...over
	};
}

function quiet(id: string, title: string): Block {
	// The server's own sentence (`NOT_ENOUGH`, slices/insights/statements.py): a shorter one here
	// fits tiles that the real one does not.
	return block(id, title, {
		floor_reached: false,
		statements: [line("There isn't enough activity in this period to show yet.")]
	});
}

function voice(kind: 'headline' | 'compared', headline: string, context: string) {
	return { kind, headline: line(headline), context: line(context) };
}

function bars(
	labels: readonly string[],
	unit: Unit = 'ms',
	kinds = ['video', 'image', 'gif', 'theater']
): Chart {
	return {
		kind: 'bars',
		unit,
		today: null,
		caption: line('The busiest of them, by a long way.'),
		bars: labels.map((label, at) => {
			const parts = kinds.map((kind, k) => ({
				kind,
				value: ((at * 7 + k * 3) % 11) * 4 * MINUTE,
				said: ''
			}));
			return { label, said: '', parts };
		})
	};
}

function share(parts: readonly [string, number][]): Chart {
	return {
		kind: 'share',
		unit: 'ms',
		today: null,
		caption: [],
		bars: [
			{ label: '', said: '', parts: parts.map(([kind, value]) => ({ kind, value, said: '' })) }
		]
	};
}

const PEOPLE = [
	'Anne Marie Halstead',
	'Anouk Vestergaard',
	'Talia Brandt Dorian',
	'Yara Bellweather',
	'Alvarine Renwick'
];
const SITES = [
	'Northlight Studio Collection',
	'Marrowvale Studios',
	'Quillmoor Interlude',
	'Larkspur Studios',
	'Riverbend Clips'
];
const SETS = [
	'the lighthouse at the end of the long pier',
	'harbour lights over the water',
	'two summers by the sea',
	'a very long walk home',
	'quiet mornings'
];
const SCREENS = ['Recently viewed', 'Photo Sets', 'Collections', 'Favorites', 'Downloads'];
const TASKS = [
	'Looking for faces',
	'Fingerprinting songs',
	'Creating previews',
	'Reading details',
	'Checking files'
];
const CARDS = [
	'Who is this?',
	'Is this the same person?',
	'Which Site is this from?',
	'Name this face',
	'Filed under'
];
const HOURS = Array.from({ length: 24 }, (_, hour) => String(hour).padStart(2, '0'));
const WEEK = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function days(from: string, count: number) {
	const start = Date.parse(`${from}T00:00:00Z`);
	return Array.from({ length: count }, (_, at) => ({
		day: new Date(start + at * 86_400_000).toISOString().slice(0, 10),
		value: (at * 5) % 9,
		said: ''
	}));
}

const people = (said: string) =>
	PEOPLE.map((name, at) =>
		row(
			name,
			'person',
			at === 3 ? `/api/people/p${at}/missing` : `/api/people/p${at}/cover`,
			(9 - at) * HOUR,
			at === 0 ? said : `${9 - at} hours`
		)
	);

interface Shape {
	period: Period;
	from: string;
	to: string;
	/** The overview's bars. */
	labels: readonly string[];
	/** A year's days, sent as the overview's calendar. */
	calendar?: number;
	/** The days the visits tile draws. */
	visitDays: number;
	/** How a sentence names the period: "today", "this week". */
	when: string;
}

/** The overview and the first screen's lists. */
function viewing(shape: Shape): Block[] {
	const viewed = figure('Viewed', 119 * MINUTE, 'ms', '1 hour 59 minutes');
	const visits = figure('Visits', 12_345, 'count', '12,345');
	const third =
		shape.period === 'day'
			? figure('First opened at', 23 * 60 + 59, 'minute_of_day', '11:59 PM')
			: figure('Daily average', 30_000, 'ms', 'under a minute');
	const overview = block('overview', 'Overview', {
		statements: [
			line(
				`You viewed 1 hour 59 minutes ${shape.when}: 1 hour 9 minutes of videos, 29 minutes of pictures, 2 minutes of GIFs, 19 minutes in Theater.`
			),
			line('That is 40 minutes more than the one before.')
		],
		figures: [viewed, visits, third],
		chart: bars(shape.labels),
		calendar: shape.calendar ? { unit: 'ms', days: days(shape.from, shape.calendar) } : null,
		voices: [
			voice(
				'headline',
				'A big night for videos',
				'Your longest stretch in weeks, most of it after dark.'
			),
			voice(
				'compared',
				'Up on the one before',
				'About 40 minutes more, and nearly all of it videos.'
			)
		]
	});
	const most = block('most_viewed', 'Most viewed', {
		statements: [
			line(
				`Your most-viewed Person ${shape.when} was `,
				piece(PEOPLE[0], 'person', 'p0'),
				': 9 hours, 38 videos.'
			)
		],
		lists: [
			{ title: 'People', rows: people('9 hours') },
			{
				title: 'Sites',
				rows: SITES.map((name, at) =>
					row(name, 'site', `/api/sites/s${at}/cover`, (5 - at) * HOUR, `${5 - at} hours`)
				)
			},
			{
				title: 'Photo Sets',
				rows: SETS.map((name, at) =>
					row(name, 'photo_set', `/api/photo-sets/a${at}/cover`, (5 - at) * HOUR, `${5 - at} hours`)
				)
			},
			{
				title: 'Files',
				rows: [
					row(
						'harbour_lights_over_the_water_at_dusk_final_edit_2026_v3.mp4',
						'asset',
						shape.period === 'all' ? '/api/assets/f0/missing' : '/api/assets/f0/thumb',
						12_345,
						'12,345 views',
						'views'
					)
				]
			}
		]
	});
	return [overview, most];
}

/** The families' blocks. */
function families(shape: Shape): Block[] {
	const day = shape.period === 'day';
	const byKind = block('by_kind', 'By kind', {
		statements: [
			line('12,345 files opened, 1,234 of them more than three times, across 345 Photo Sets.')
		],
		figures: [
			figure('Files opened', 12_345, 'count', '12,345'),
			figure('Files you came back to', 1_234, 'count', '1,234'),
			figure('Photo Sets looked through', 345, 'count', '345')
		],
		chart: share([
			['video', 69 * MINUTE],
			['image', 29 * MINUTE],
			['gif', 2 * MINUTE],
			['theater', 19 * MINUTE]
		])
	});
	const when = block('when', 'When', {
		statements: [
			line(
				`Your earliest start was 12:01 AM on Wednesday, and your latest finish was 11:59 PM on Saturday.`
			),
			line('You viewed the most on Saturdays: 1 hour 59 minutes.')
		],
		figures: [
			figure('Earliest start', 1, 'minute_of_day', '12:01 AM', false),
			figure('Latest finish', 23 * 60 + 59, 'minute_of_day', '11:59 PM', false)
		],
		chart: day ? null : bars(HOURS)
	});
	const sittings = block('sittings', 'Visits', {
		statements: [
			line(`You opened Sift 12,345 times ${shape.when}.`),
			line(
				'The first thing you opened was most often ',
				piece(PEOPLE[1], 'person', 'p1'),
				': 345 times.'
			)
		],
		figures: [figure('Times you opened Sift', 12_345, 'count', '12,345')],
		lists: [
			{
				title: 'First opened',
				rows: PEOPLE.map((name, at) =>
					row(
						name,
						'person',
						`/api/people/q${at}/cover`,
						345 - at * 50,
						`${345 - at * 50} times`,
						'times'
					)
				)
			}
		]
	});
	const opinions = block('opinions', 'Opinions', {
		statements: [
			line('You rated 1,234 files and added 345 to your favorites.'),
			line(`You pressed O 12,345 times ${shape.when}.`)
		],
		figures: [
			figure('Rated', 1_234, 'files', '1,234 files'),
			figure('Added to favorites', 345, 'files', '345 files'),
			figure('O count', 12_345, 'count', '12,345')
		]
	});
	const theater = block('theater', 'Theater', {
		statements: [
			line(
				"You spent 1 hour 59 minutes in Theater, mostly on your Saved Layout '",
				piece('Nine across the whole wall', 'wall', 'w0'),
				"'."
			)
		],
		figures: [
			figure('In Theater', 119 * MINUTE, 'ms', '1 hour 59 minutes'),
			figure('Visits', 1_234, 'count', '1,234'),
			figure('Files in Theater', 12_345, 'count', '12,345')
		],
		lists: [
			{
				title: 'Saved Layouts',
				rows: [
					'Nine across the whole wall',
					'Four corners',
					'One big and two small',
					'The tall column',
					'Sixteen up'
				].map((name, at) => row(name, 'wall', null, (5 - at) * HOUR, `${5 - at} hours`))
			}
		]
	});
	const organizing = block('organizing', 'Organizing', {
		statements: [
			line(`You answered 12,345 questions ${shape.when}.`),
			line('1,234 faces named and 12,345 files filed.')
		],
		figures: [
			figure('Questions answered', 12_345, 'count', '12,345'),
			figure('Faces named', 1_234, 'count', '1,234'),
			figure('Files filed', 12_345, 'count', '12,345')
		],
		lists: [
			{
				title: 'By card',
				rows: CARDS.map((name, at) =>
					row(name, 'place', null, 12_345 - at * 2_000, `${12_345 - at * 2_000}`, 'count')
				)
			}
		]
	});
	const arrived = block('arrived', 'What was imported', {
		statements: [
			line(`12,345 files were imported ${shape.when}.`),
			line('1,234 files were deleted.')
		],
		figures: [
			figure('Imported', 12_345, 'files', '12,345 files'),
			figure('Deleted', 1_234, 'files', '1,234 files')
		],
		chart:
			shape.period === 'all'
				? bars(
						MONTHS.map((month) => `${month} 2026`),
						'count',
						['added']
					)
				: null,
		lists: [
			{
				title: 'By Site',
				rows: SITES.map((name, at) =>
					row(
						name,
						'site',
						`/api/sites/t${at}/cover`,
						12_345 - at * 2_000,
						`${12_345 - at * 2_000} files`,
						'files'
					)
				)
			}
		]
	});
	const machine = block('machine', 'What Sift did', {
		statements: [
			line(`Sift worked for 1 hour 59 minutes ${shape.when}.`),
			line('It found 12,345 faces and fingerprinted 1,234 files.')
		],
		figures: [
			figure('Tasks', 119 * MINUTE, 'ms', '1 hour 59 minutes'),
			figure('Faces found', 12_345, 'count', '12,345'),
			figure('Files fingerprinted', 1_234, 'count', '1,234')
		],
		lists: [
			{
				title: 'By task',
				rows: TASKS.map((name, at) =>
					row(name, null, null, (59 - at * 10) * MINUTE, `${59 - at * 10} minutes`)
				)
			}
		]
	});
	return [byKind, when, sittings, opinions, theater, organizing, arrived, machine];
}

/** The four blocks about using Sift itself. */
function use(shape: Shape): Block[] {
	const visits = block('use_visits', 'Time in Sift', {
		statements: [line('12,345 visits to Sift, 1 hour 59 minutes in all.')],
		voices: [
			voice(
				'headline',
				'Saturday was the busy one',
				'1,234 visits that day, against 345 on a usual day.'
			)
		],
		figures: [
			figure('Usual visit', 30_000, 'ms', 'under a minute'),
			figure('Longest visit', 119 * MINUTE, 'ms', '1 hour 59 minutes')
		],
		calendar:
			shape.period === 'day' ? null : { unit: 'count', days: days(shape.from, shape.visitDays) }
	});
	const opened = block('opened_from', 'Where you open files', {
		statements: [line('12,345 views began on a screen of Sift.')],
		voices: [
			voice('headline', 'Mostly from Recently viewed', '1,234 of your 12,345 views began there.')
		],
		figures: [figure('Opened from Recently viewed', 12_345, 'views', '12,345 views')],
		lists: [
			{
				title: 'Where you open files',
				rows: SCREENS.map((name, at) =>
					row(name, null, null, 12_345 - at * 2_000, `${12_345 - at * 2_000} views`, 'views')
				)
			}
		]
	});
	const devices = block('devices', 'Your devices', {
		statements: [line('1 hour 59 minutes in Sift, by the kind of device.')],
		voices: [voice('headline', 'Mostly on the computer', 'Most of your time in Sift was there.')],
		figures: [figure('Computer', 119 * MINUTE, 'ms', '1 hour 59 minutes')],
		chart: share([
			['computer', 80 * MINUTE],
			['phone', 20 * MINUTE],
			['tablet', 10 * MINUTE],
			['app', 5 * MINUTE],
			['remote', 4 * MINUTE]
		])
	});
	const screens = block('screens', 'Your screens', {
		statements: [line('1 hour 59 minutes with a screen of Sift in front.')],
		voices: [
			voice(
				'headline',
				'Most of it on Recently viewed',
				'Under a minute there, then Photo Sets with under a minute.'
			)
		],
		figures: [figure('Recently viewed', 30_000, 'ms', 'under a minute')],
		lists: [
			{
				title: 'Time on each screen',
				rows: SCREENS.map((name, at) =>
					row(name, null, null, 30_000 - at * 4_000, 'under a minute')
				)
			}
		]
	});
	return [visits, opened, devices, screens];
}

function alongside(): Block {
	return block('alongside', 'Alongside', {
		statements: [
			line(
				'Over 9 weeks, the weeks you viewed Theater most were the weeks you added the most files to your favorites.'
			),
			line(
				'Over 9 weeks, the weeks you viewed ',
				piece(PEOPLE[0], 'person', 'p0'),
				' most were the weeks you opened Sift most often.'
			)
		],
		figures: [
			figure('Time in Theater', 119 * MINUTE, 'ms', '1 hour 59 minutes', false),
			figure('Added to favorites', 345, 'count', '345', false),
			figure('Time viewing', 119 * MINUTE, 'ms', '1 hour 59 minutes', false),
			figure('Times you opened Sift', 12_345, 'count', '12,345', false)
		]
	});
}

function answer(shape: Shape): Page {
	return {
		period: shape.period,
		from: shape.from,
		to: shape.to,
		today_is_live: false,
		first_sentences: [
			line(`You viewed 1 hour 59 minutes ${shape.when}, more than on any day in the month before.`)
		],
		blocks: [
			...viewing(shape),
			...families(shape),
			...(shape.period === 'day' ? [] : [alongside()]),
			...use(shape)
		]
	};
}

/** A day below every floor: each block its one line. */
function belowEveryFloor(): Page {
	const ids: [string, string][] = [
		['overview', 'Overview'],
		['most_viewed', 'Most viewed'],
		['by_kind', 'By kind'],
		['theater', 'Theater'],
		['sittings', 'Visits'],
		['when', 'When'],
		['opinions', 'Opinions'],
		['organizing', 'Organizing'],
		['arrived', 'What was imported'],
		['machine', 'What Sift did'],
		['use_visits', 'Time in Sift'],
		['opened_from', 'Where you open files'],
		['devices', 'Your devices'],
		['screens', 'Your screens']
	];
	return {
		period: 'day',
		from: '2026-09-14',
		to: '2026-09-14',
		today_is_live: false,
		first_sentences: [
			line('Insights start once you have viewed a few things. Sift is keeping count from today.')
		],
		blocks: ids.map(([id, title]) => quiet(id, title))
	};
}

export const ANSWERS: readonly { name: string; answer: Page }[] = [
	{ name: 'quiet', answer: belowEveryFloor() },
	{
		name: 'day',
		answer: answer({
			period: 'day',
			from: '2026-09-14',
			to: '2026-09-14',
			labels: HOURS,
			visitDays: 1,
			when: 'yesterday'
		})
	},
	{
		name: 'week',
		answer: answer({
			period: 'week',
			from: '2026-09-07',
			to: '2026-09-13',
			labels: WEEK,
			visitDays: 7,
			when: 'last week'
		})
	},
	{
		name: 'month',
		answer: answer({
			period: 'month',
			from: '2026-08-01',
			to: '2026-08-31',
			labels: Array.from({ length: 31 }, (_, at) => String(at + 1)),
			visitDays: 31,
			when: 'in August'
		})
	},
	{
		name: 'year',
		answer: answer({
			period: 'year',
			from: '2025-01-01',
			to: '2025-12-31',
			labels: MONTHS,
			calendar: 365,
			visitDays: 365,
			when: 'in 2025'
		})
	},
	{
		name: 'all',
		answer: answer({
			period: 'all',
			from: '2024-01-01',
			to: '2026-09-14',
			labels: MONTHS.map((month) => `${month} 2026`),
			visitDays: 365,
			when: 'in all'
		})
	}
];
