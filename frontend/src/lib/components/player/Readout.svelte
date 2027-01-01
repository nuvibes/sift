<script lang="ts" module>
	export interface Fact {
		name: string;
		value: string;
	}
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: this is a description list. */

	interface Props {
		facts: Fact[];
		label?: string;
	}

	let { facts, label }: Props = $props();
</script>

<dl class="readout" aria-label={label}>
	{#each facts as fact (fact.name)}
		<dt>{fact.name}</dt>
		<dd>{fact.value}</dd>
	{/each}
</dl>

<style>
	.readout {
		display: grid;
		grid-template-columns: auto auto;
		gap: var(--space-half) var(--space-3);
		margin: 0;
	}

	dt {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	dd {
		margin: 0;
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		text-align: end;
	}
</style>
