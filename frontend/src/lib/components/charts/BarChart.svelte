<script lang="ts">
	import type { Snippet } from 'svelte';

	import { Pointing } from '$lib/components/charts/pointing.svelte';
	import type { ChartBar, Series } from '$lib/components/charts/series';
	import { CHART_WORDS } from '$lib/components/charts/words';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	interface Props {
		bars: readonly ChartBar[];
		series: readonly Series[];
		today?: number | null;
		format: (value: number) => string;
		label: string;
		caption?: Snippet;
		held?: number | null;
	}

	let { bars, series, today = null, format, label, caption, held = null }: Props = $props();

	const MOST_LABELS = 16;
	const PHONE_LABELS = 6;
	const CLOSE_BARS = 12;

	const paint = $derived(new Map(series.map((one) => [one.id, one])));
	const totals = $derived(bars.map((bar) => bar.parts.reduce((sum, p) => sum + p.value, 0)));
	const top = $derived(Math.max(0, ...totals));
	const drawn = $derived(
		series.filter((one) =>
			bars.some((bar) => bar.parts.some((p) => p.series === one.id && p.value > 0))
		)
	);
	const most = $derived(phoneWidth.yes && bars.length > CLOSE_BARS ? PHONE_LABELS : MOST_LABELS);
	const every = $derived(Math.max(1, Math.ceil(bars.length / most)));

	function partsOf(bar: ChartBar) {
		return series.flatMap((one) => bar.parts.filter((p) => p.series === one.id && p.value > 0));
	}

	const whenOf = (index: number) =>
		index === today ? `${bars[index].label}, ${CHART_WORDS.soFar}` : bars[index].label;

	const pointing = new Pointing(() => bars.length);

	function saidOf(index: number): string {
		const parts = partsOf(bars[index]).map(
			(part) => `${paint.get(part.series)?.label ?? part.series} ${format(part.value)}`
		);
		return [whenOf(index), ...(parts.length > 0 ? parts : [format(0)])].join(', ');
	}
</script>

<figure class="bar-chart">
	{#if drawn.length > 1}
		<ul class="key" aria-hidden="true">
			{#each drawn as one (one.id)}
				<li><span class="swatch" style:background-color={one.paint}></span>{one.label}</li>
			{/each}
		</ul>
	{/if}

	<p class="scale" aria-hidden="true">
		{#if top > 0}{CHART_WORDS.top} {format(top)}{/if}
	</p>

	<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
	<div
		class="plot"
		role="group"
		tabindex="0"
		aria-label={pointing.at === null ? label : `${label}: ${saidOf(pointing.at)}`}
		onkeydown={pointing.keydown}
		onfocus={pointing.focus}
		onblur={pointing.blur}
	>
		{#each bars as bar, index (index)}
			{#snippet detail()}
				<span class="tip">
					{#each partsOf(bar) as part (part.series)}
						<span class="part-words">
							<span class="swatch" style:background-color={paint.get(part.series)?.paint}
							></span>{paint.get(part.series)?.label ?? part.series}
							<span class="figure">{format(part.value)}</span>
						</span>
					{:else}
						<span class="part-words">{format(0)}</span>
					{/each}
				</span>
			{/snippet}
			<div
				class="column"
				class:pointed={pointing.at === index || held === index}
				class:today={today === index}
				aria-hidden="true"
				onpointerenter={() => pointing.point(index)}
				onpointerleave={() => pointing.point(null)}
			>
				<Tooltip
					label={whenOf(index)}
					{detail}
					placement="top"
					stretch
					shrinks
					held={pointing.held(index) || held === index}
				>
					<div class="mark">
						<div class="room">
							{#if top > 0 && totals[index] > 0}
								<div class="stack" style:block-size={`${(totals[index] / top) * 100}%`}>
									{#each partsOf(bar) as part (part.series)}
										<span
											class="part"
											data-series={part.series}
											style:flex-grow={part.value}
											style:background-color={paint.get(part.series)?.paint}
										></span>
									{/each}
								</div>
							{/if}
						</div>
						<span class="tick">{index % every === 0 ? bar.label : ''}</span>
					</div>
				</Tooltip>
			</div>
		{/each}
	</div>

	{#if caption}
		<figcaption>{@render caption()}</figcaption>
	{/if}
</figure>

<style>
	.bar-chart {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
		margin: 0;
	}

	.key {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-1) var(--space-4);
		margin: 0;
		padding: 0;
		list-style: none;
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.key li,
	.part-words {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
	}

	.swatch {
		display: inline-block;
		inline-size: var(--chart-key-mark);
		block-size: var(--chart-key-mark);
		border-radius: var(--radius-sm);
	}

	.scale {
		min-block-size: 1lh;
		margin: 0;
		font: var(--text-micro);
		color: var(--sift-ink-3);
	}

	.tip {
		display: grid;
		gap: var(--space-1);
		color: var(--sift-ink-2);
	}

	.figure {
		color: var(--sift-ink);
		font-variant-numeric: tabular-nums;
	}

	.plot {
		display: grid;
		grid-auto-flow: column;
		grid-auto-columns: minmax(0, 1fr);
		block-size: var(--chart-height);
	}

	.column {
		display: flex;
		min-inline-size: 0;
	}

	.mark {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-inline-size: 0;
	}

	.room {
		display: flex;
		flex: 1;
		align-items: flex-end;
		min-block-size: 0;
		border-block-end: 1px solid var(--sift-line);
	}

	.stack {
		display: flex;
		flex-direction: column-reverse;
		gap: var(--chart-mark-gap);
		inline-size: calc(100% - var(--chart-mark-gap));
		max-inline-size: var(--chart-bar-width);
		margin-inline: auto;
		overflow: hidden;
		border-start-start-radius: var(--radius-sm);
		border-start-end-radius: var(--radius-sm);
	}

	.part {
		flex-basis: 0;
		transition: filter var(--dur-instant) var(--ease);
	}

	.pointed .part {
		filter: brightness(1.15);
	}

	.today .part {
		background-image: repeating-linear-gradient(
			135deg,
			transparent 0 var(--chart-mark-gap),
			var(--sift-bg) var(--chart-mark-gap) calc(2 * var(--chart-mark-gap))
		);
	}

	.tick {
		min-block-size: 1lh;
		overflow: hidden;
		font: var(--text-micro);
		color: var(--sift-ink-3);
		text-align: center;
		white-space: nowrap;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.tick {
			display: flex;
			justify-content: center;
			overflow: visible;
		}
	}

	figcaption {
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
