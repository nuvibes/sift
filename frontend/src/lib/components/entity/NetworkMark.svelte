<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';

	interface Props {
		count: number;
	}

	let { count }: Props = $props();

	const said = $derived(`${counted(count)} ${count === 1 ? 'Site' : 'Sites'} within`);
</script>

{#if count > 0}
	<span class="network">
		<span class="glyph"><Icon name="hub" size={14} /></span>
		<span class="words">{said}</span>
	</span>
{/if}

<style>
	.network {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.words {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.glyph {
		display: inline-flex;
		flex: none;
	}
</style>
