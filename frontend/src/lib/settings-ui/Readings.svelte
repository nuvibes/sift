<script lang="ts" module>
	export interface Reading {
		name: string;
		value: string;
		best?: boolean;
	}
</script>

<script lang="ts">
	interface Props {
		rows: Reading[];
		compact?: boolean;
		testid?: string;
	}

	let { rows, compact = false, testid }: Props = $props();
</script>

<dl class="readings" class:compact data-testid={testid}>
	{#each rows as one, at (`${at}:${one.name}`)}
		<div class:best={one.best}>
			<dt>{one.name}</dt>
			<dd>{one.value}</dd>
		</div>
	{/each}
</dl>

<style>
	.readings {
		margin: var(--space-3) 0 0;
	}

	.readings > div {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: baseline;
		column-gap: var(--space-6);
		padding-block: var(--space-4);
	}

	.compact > div {
		padding-block: var(--space-2);
	}

	.readings > div + div {
		border-block-start: 1px solid var(--sift-line);
	}

	.readings dt {
		color: var(--sift-ink);
		font: var(--text-body);
		font-weight: 600;
		line-height: 1.3;
	}

	.readings dd {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
		text-align: end;
	}

	.compact dt,
	.compact dd {
		font: var(--text-body-sm);
		font-variant-numeric: tabular-nums;
	}

	.compact dt {
		font-weight: 400;
	}

	.compact > .best :is(dt, dd) {
		color: var(--sift-ink);
		font-weight: 600;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.readings > div {
			grid-template-columns: minmax(0, 1fr);
			row-gap: var(--space-1);
		}

		.readings dd {
			text-align: start;
		}
	}
</style>
