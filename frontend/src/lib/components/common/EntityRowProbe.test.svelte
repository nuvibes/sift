<script lang="ts">
	import EntityRow from './EntityRow.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		icon?: IconName;
		label?: string;
		words: string[];
		adding?: boolean;
	}

	let { icon = 'person', label = 'People', words, adding = false }: Props = $props();
</script>

{#snippet adder()}
	<button type="button" class="probe-adder">Add</button>
{/snippet}

<EntityRow {icon} {label} adder={adding ? adder : undefined}>
	{#each words as word (word)}
		<span class="probe-chip">{word}</span>
	{/each}
</EntityRow>
