<script lang="ts">
	import EntityPreview from './EntityPreview.svelte';
	import { pageOf, type EntityKind } from '$lib/entity/related.svelte';

	let {
		kind = 'person',
		id = 'p-1',
		name = 'Marisol Vane',
		row
	}: {
		kind?: EntityKind;
		id?: string;
		name?: string;
		row?: { id: string; name: string };
	} = $props();
</script>

{#if row}
	<EntityPreview {kind} id={row.id} name={row.name}>
		{#snippet children({ props })}
			<a {...props} class="person" href={pageOf(kind, row.id)}>{row.name}</a>
		{/snippet}
	</EntityPreview>
{:else}
	<EntityPreview {kind} {id} {name}>
		{#snippet children({ props })}
			<a {...props} class="person" href={pageOf(kind, id)}>{name}</a>
		{/snippet}
	</EntityPreview>
{/if}
