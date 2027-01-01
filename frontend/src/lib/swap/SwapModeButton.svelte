<script lang="ts">
	/* NOT ON THE GALLERY: a singleton inside the Add button's panel, as the panel itself is. */
	import Button from '$lib/components/common/Button.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { SWAP_MODE } from '$lib/tips/hints';
	import { session } from '$lib/shell/session.svelte';
	import { swapMode } from './mode.svelte';

	interface Props {
		onpressed?: () => void;
	}

	let { onpressed }: Props = $props();

	const label = $derived(
		swapMode.on ? 'Deselect all and leave swap mode' : 'Choose what to offer in a Swap'
	);

	function pressed(): void {
		if (swapMode.on) swapMode.leave();
		else swapMode.enter();
		onpressed?.();
	}
</script>

{#if session.isAdmin}
	<Hint
		heading={SWAP_MODE.heading}
		sentence={swapMode.on ? SWAP_MODE.leaving : SWAP_MODE.sentence}
		placement="bottom"
		stretch={phoneWidth.yes}
	>
		{#if phoneWidth.yes}
			<Button icon="swap_horiz" data-tip="swap-mode" full pressed={swapMode.on} onclick={pressed}>
				{label}
			</Button>
		{:else}
			<Button
				tone="ghost"
				icon="swap_horiz"
				data-tip="swap-mode"
				aria-label={label}
				pressed={swapMode.on}
				onclick={pressed}
			/>
		{/if}
	</Hint>
{/if}
