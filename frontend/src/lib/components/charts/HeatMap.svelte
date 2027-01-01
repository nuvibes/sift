<script lang="ts">
	import type { Snippet } from 'svelte';

	import { Pointing } from '$lib/components/charts/pointing.svelte';
	import { LEVEL_PAINT, levels } from '$lib/components/charts/series';
	import { CHART_WORDS } from '$lib/components/charts/words';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { calendarDay } from '$lib/shell/when';

	interface Props {
		days: readonly { day: string; value: number }[];
		format: (value: number) => string;
		label: string;
		caption?: Snippet;
		held?: number | null;
	}

	let { days, format, label, caption, held = null }: Props = $props();

	function dayNumber(iso: string): number {
		const [year, month, day] = iso.split('-').map(Number);
		return Math.floor(Date.UTC(year, month - 1, day) / 86_400_000);
	}

	const first = $derived(days.length > 0 ? dayNumber(days[0].day) : 0);
	const lead = $derived((((first + 3) % 7) + 7) % 7);
	const level = $derived(levels(days.map((one) => one.value)));

	const cells = $derived(
		days.map((one) => {
			const at = dayNumber(one.day) - first + lead;
			return { ...one, row: (at % 7) + 1, column: Math.floor(at / 7) + 1 };
		})
	);

	const pointing = new Pointing(() => days.length, {
		ArrowUp: -1,
		ArrowDown: 1,
		ArrowLeft: -7,
		ArrowRight: 7
	});
	const pointed = $derived(pointing.at === null ? null : (cells[pointing.at] ?? null));
</script>

<figure class="heat-map">
	<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
	<div
		class="grid"
		role="group"
		tabindex="0"
		aria-label={pointed === null
			? label
			: `${label}: ${calendarDay(pointed.day)}, ${format(pointed.value)}`}
		onkeydown={pointing.keydown}
		onfocus={pointing.focus}
		onblur={pointing.blur}
	>
		{#each cells as cell, index (cell.day)}
			{#snippet detail()}
				<span class="figure">{format(cell.value)}</span>
			{/snippet}
			<span
				class="cell"
				class:pointed={pointing.at === index || held === index}
				data-level={level(cell.value)}
				aria-hidden="true"
				style:grid-row={cell.row}
				style:grid-column={cell.column}
				style:background-color={LEVEL_PAINT[level(cell.value)]}
				onpointerenter={() => pointing.point(index)}
				onpointerleave={() => pointing.point(null)}
			>
				<Tooltip
					label={calendarDay(cell.day)}
					{detail}
					placement="top"
					stretch
					shrinks
					held={pointing.held(index) || held === index}
				>
					<span class="hit"></span>
				</Tooltip>
			</span>
		{/each}
	</div>

	<div class="key" aria-hidden="true">
		<span>{CHART_WORDS.less}</span>
		{#each LEVEL_PAINT as paint, index (index)}
			<span class="cell" style:background-color={paint}></span>
		{/each}
		<span>{CHART_WORDS.more}</span>
	</div>

	{#if caption}
		<figcaption>{@render caption()}</figcaption>
	{/if}
</figure>

<style>
	.heat-map {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
		margin: 0;
	}

	.grid {
		display: grid;
		align-self: flex-start;
		max-inline-size: 100%;
		grid-template-rows: repeat(7, auto);
		grid-auto-columns: minmax(0, calc(var(--page-measure) / 53 - var(--chart-mark-gap)));
		gap: var(--chart-mark-gap);
	}

	.cell {
		display: flex;
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
		transition: outline-color var(--dur-instant) var(--ease);
		outline: 1px solid transparent;
	}

	.grid .pointed {
		outline-color: var(--sift-ink-2);
	}

	.hit {
		flex: 1;
	}

	.figure {
		font-variant-numeric: tabular-nums;
	}

	.key {
		display: flex;
		align-items: center;
		gap: var(--chart-mark-gap);
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.key .cell {
		inline-size: calc(var(--page-measure) / 53 - var(--chart-mark-gap));
	}

	.key span:first-child {
		margin-inline-end: var(--space-1);
	}

	.key span:last-child {
		margin-inline-start: var(--space-1);
	}

	figcaption {
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
