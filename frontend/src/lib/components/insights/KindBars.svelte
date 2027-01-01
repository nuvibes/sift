<script lang="ts" module>
	import type { components } from '$lib/api/schema';
	import { wordsOf } from '$lib/components/insights/figures';

	type Chart = components['schemas']['Chart'];

	export function chartWords(chart: Chart): (value: number) => string {
		return wordsOf(
			[
				...chart.bars.map((bar) => ({
					value: bar.parts.reduce((sum, p) => sum + p.value, 0),
					said: bar.said
				})),
				...chart.bars.flatMap((bar) => bar.parts)
			],
			chart.unit
		);
	}
</script>

<script lang="ts">
	import BarChart from '$lib/components/charts/BarChart.svelte';
	import ShareBar from '$lib/components/charts/ShareBar.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';

	import { seriesOf } from '$lib/components/insights/series';
	import { INSIGHTS_WORDS } from '$lib/components/insights/words';

	interface Props {
		chart: Chart;
		label: string;
	}

	let { chart, label }: Props = $props();

	const series = $derived(seriesOf(chart.bars.flatMap((bar) => bar.parts.map((p) => p.kind))));
	const bars = $derived(
		chart.bars.map((bar) => ({
			label: bar.label,
			parts: bar.parts.map((p) => ({ series: p.kind, value: p.value }))
		}))
	);
	const words = $derived(chartWords(chart));
	const said = $derived(chart.caption ?? []);
</script>

{#snippet sentence()}
	<HistorySentence pieces={said} />
{/snippet}

{#if chart.kind === 'share'}
	<ShareBar
		parts={series.map((one) => ({
			series: one,
			value: chart.bars[0]?.parts.find((p) => p.kind === one.id)?.value ?? 0
		}))}
		format={words}
		label={INSIGHTS_WORDS.byKind}
	/>
{:else}
	<BarChart
		{bars}
		{series}
		today={chart.today ?? null}
		format={words}
		{label}
		caption={said.length > 0 ? sentence : undefined}
	/>
{/if}
