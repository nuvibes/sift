<script lang="ts">
	/* WHY NOT BITS-UI: two of the app's own Buttons, one over the other. */

	/*
	 * The end of the filters bar: the pin, over the press that saves what is on it. The pin says
	 * whether the chips stay on screen once the panel shuts; saving keeps them under a name.
	 */
	import { Button } from '$lib/components/common';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	interface Props {
		/** The pin, or null where the chips are always drawn and there is nothing to choose. */
		pin: { on: boolean } | null;
		/** Save what is on the bar; absent while nothing is. */
		onsave?: () => void;
	}

	let { pin, onsave }: Props = $props();

	const says = $derived(pin?.on ? 'Unpin the filters bar' : 'Pin the filters bar');
</script>

<div class="keeping" class:both={pin !== null}>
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

	/* As tall as both from the start, so the first pick moves nothing under the bar. */
	.both {
		min-block-size: calc(2 * var(--control-height) + var(--space-half));
	}
</style>
