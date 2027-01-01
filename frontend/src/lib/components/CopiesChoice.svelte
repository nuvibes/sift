<script lang="ts">
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ChoiceGroup from '$lib/components/common/ChoiceGroup.svelte';
	import { partsOf, type FileCopy } from '$lib/organize/copies';

	interface Props {
		copies: FileCopy[];
		value: string | null;
		label: string;
	}

	let { copies, value = $bindable(), label }: Props = $props();
</script>

{#if copies.length > 1}
	<p class="question" aria-hidden="true">{label}</p>
	<ChoiceGroup {label} layout="column" value={value ?? ''} onchange={(next) => (value = next)}>
		{#each copies as copy (copy.location_id)}
			{@const parts = partsOf(copy.path)}
			<ChoiceCard value={copy.location_id} name={parts.name} note={parts.folder} />
		{/each}
	</ChoiceGroup>
{/if}

<style>
	.question {
		margin: 0 0 var(--space-2);
		font: var(--text-label);
		color: var(--sift-ink-2);
	}
</style>
