<script lang="ts">
	/* WHY NOT BITS-UI: two of the app's own Buttons, one over the other. */

	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	interface Props {
		pin: { on: boolean } | null;
		onsave?: () => void;
		across?: boolean;
	}

	let { pin, onsave, across = false }: Props = $props();

	const says = $derived(pin?.on ? 'Unpin the filters bar' : 'Pin the filters bar');
</script>

<div class="keeping" class:both={pin !== null && !across} class:across>
	{#if pin}
		<Tooltip label={says}>
			<Button
				tone="ghost"
				icon="keep"
				aria-label={says}
				pressed={pin.on}
				onclick={() => (pin.on = !pin.on)}
			/>
		</Tooltip>
	{/if}
	{#if onsave}
		<Tooltip label="Add to saved filters">
			<Button tone="ghost" icon="filter_plus" aria-label="Add to saved filters" onclick={onsave} />
		</Tooltip>
	{/if}
</div>

<style>
	.keeping {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
	}

	.across {
		flex-direction: row;
	}

	.both {
		min-block-size: calc(2 * var(--control-height) + var(--space-half));
	}
</style>
