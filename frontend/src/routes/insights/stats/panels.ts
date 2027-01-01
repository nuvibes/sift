import type { TableRow } from '$lib/components/charts/table';
import { CHART_WORDS } from '$lib/components/charts/words';
import { figureWords, saidOf, wordsOf, type Figure } from '$lib/components/insights/figures';
import { chartWords } from '$lib/components/insights/KindBars.svelte';
import type { InsightsBlock as Block } from '$lib/components/insights/period';
import { seriesOf } from '$lib/components/insights/series';
import { INSIGHTS_WORDS, STATS_WORDS } from '$lib/components/insights/words';
import { calendarDay } from '$lib/shell/when';

export type Family = keyof typeof STATS_WORDS.families;

export const FAMILIES = Object.keys(STATS_WORDS.families) as Family[];

const BLOCK_FAMILY: Record<string, Family> = {
	opinions: 'organizing',
	organizing: 'organizing',
	theater: 'theater',
	arrived: 'downloads',
	machine: 'downloads',
	alongside: 'alongside'
};

const LIST_FAMILY: Record<string, Family> = {
	'most_viewed:person': 'people',
	'most_viewed:site': 'sites',
	'sittings:person': 'people'
};

const DRAWN_ELSEWHERE = new Set(['recaps', 'path']);

export interface Table {
	caption: string;
	head: string;
	columns: string[];
	rows: TableRow[];
	ranked?: boolean;
	figures?: Figure[];
	labels?: string[];
	shares?: number[];
}

export type Part =
	| { kind: 'figures' }
	| { kind: 'bars' }
	| { kind: 'days' }
	| { kind: 'list'; index: number }
	| { kind: 'words' };

export interface Panel {
	id: string;
	block: Block;
	part: Part;
	family: Family;
	table: Table | null;
	wide: boolean;
	tall: boolean;
	sentence: Block['statements'][number] | null;
	defines: { label: string; pieces: Figure['defines'] }[];
}

const hasDefinition = (figure: Figure) => figure.defines.length > 0;

const LONG = 12;

function figuresOf(block: Block, labels: string[]): Table | null {
	if (block.figures.length === 0) return null;
	const hidden = block.figures.some((figure) => figure.hidden_part > 0);
	const trend = block.figures.some((figure) => (figure.trend ?? []).length > 0);
	return {
		figures: block.figures,
		labels,
		caption: STATS_WORDS.figures,
		head: STATS_WORDS.what,
		columns: [
			STATS_WORDS.figure,
			...(hidden ? [INSIGHTS_WORDS.hidden] : []),
			...(trend ? [STATS_WORDS.trend] : [])
		],
		rows: block.figures.map((figure) => ({
			label: figure.label,
			cells: [
				saidOf(figure.said, figure.value, figure.unit),
				...(hidden
					? [
							figure.hidden_part > 0
								? saidOf(figure.hidden_said, figure.hidden_part, figure.unit)
								: ''
						]
					: []),
				...(trend
					? [(figure.trend ?? []).map((value) => figureWords(value, figure.unit)).join(', ')]
					: [])
			]
		}))
	};
}

function barsOf(block: Block): Table | null {
	const chart = block.chart;
	if (!chart || chart.bars.length === 0) return null;
	const series = seriesOf(chart.bars.flatMap((bar) => bar.parts.map((part) => part.kind)));
	const words = chartWords(chart);
	const share = chart.kind === 'share';
	return {
		caption: share ? STATS_WORDS.kinds : STATS_WORDS.bars,
		head: share ? STATS_WORDS.what : CHART_WORDS.when,
		columns: series.map((one) => one.label),
		rows: chart.bars.map((bar, index) => ({
			label: index === chart.today ? `${bar.label}, ${CHART_WORDS.soFar}` : bar.label,
			cells: series.map((one) => words(bar.parts.find((p) => p.kind === one.id)?.value ?? 0))
		}))
	};
}

function daysOf(block: Block): Table | null {
	const calendar = block.calendar;
	if (!calendar || calendar.days.length === 0) return null;
	const words = wordsOf(calendar.days, calendar.unit);
	return {
		caption: STATS_WORDS.days,
		head: CHART_WORDS.when,
		columns: [block.title],
		rows: calendar.days.map((one) => ({ label: calendarDay(one.day), cells: [words(one.value)] }))
	};
}

function listOf(list: Block['lists'][number]): Table {
	return {
		caption: list.title,
		head: STATS_WORDS.name,
		columns: [STATS_WORDS.figure],
		ranked: true,
		shares: list.rows.map((row) => row.value),
		rows: list.rows.map((row) => ({
			label: row.piece.text,
			cells: [saidOf(row.said, row.value, row.unit)]
		}))
	};
}

function listName(list: Block['lists'][number], index: number): string {
	return list.rows[0]?.piece.kind ?? `list-${index + 1}`;
}

function panelsOf(block: Block, labels: string[]): Panel[] {
	const family = BLOCK_FAMILY[block.id] ?? 'viewing';
	const panel = (part: Part, name: string, table: Table | null, wide = false, tall = false) => ({
		id: `${block.id}-${name}`,
		block,
		part,
		family,
		table,
		wide,
		tall,
		sentence: null,
		defines: []
	});
	const words = [panel({ kind: 'words' }, 'words', null)];
	if (!block.floor_reached) return words;

	const figures = figuresOf(block, labels);
	const bars = barsOf(block);
	const days = daysOf(block);
	const unitDefined = (unit: string) =>
		block.figures
			.filter((figure) => figure.unit === unit && hasDefinition(figure))
			.slice(0, 1)
			.map((figure) => ({ label: figure.label, pieces: figure.defines }));
	const drawn: Panel[] = [];
	if (figures)
		drawn.push({
			...panel({ kind: 'figures' }, 'figures', figures),
			defines: block.figures
				.filter(hasDefinition)
				.map((figure) => ({ label: figure.label, pieces: figure.defines }))
		});
	if (bars && block.chart)
		drawn.push({
			...panel(
				{ kind: 'bars' },
				'bars',
				bars,
				block.chart.bars.length > LONG,
				block.chart.kind !== 'share'
			),
			defines: unitDefined(block.chart.unit)
		});
	if (days && block.calendar)
		drawn.push({
			...panel({ kind: 'days' }, 'days', days, true, true),
			defines: unitDefined(block.calendar.unit)
		});
	block.lists.forEach((list, index) => {
		const name = listName(list, index);
		drawn.push({
			...panel({ kind: 'list', index }, name, listOf(list)),
			family: LIST_FAMILY[`${block.id}:${name}`] ?? family
		});
	});
	if (drawn.length === 0) return block.statements.length > 0 ? words : [];
	if (block.statements[0]) drawn[0].sentence = block.statements[0];
	return drawn;
}

export function familiesOf(blocks: readonly Block[]): { family: Family; panels: Panel[] }[] {
	const labels = (blocks.find((block) => block.id === 'overview')?.chart?.bars ?? []).map(
		(bar) => bar.label
	);
	const panels = blocks
		.filter((block) => !DRAWN_ELSEWHERE.has(block.id))
		.flatMap((block) => panelsOf(block, labels));
	return FAMILIES.map((family) => ({
		family,
		panels: panels.filter((one) => one.family === family)
	})).filter((one) => one.panels.length > 0);
}

export function answers(panel: Panel, hash: string): boolean {
	return hash !== '' && (panel.id === hash || panel.block.id === hash);
}
