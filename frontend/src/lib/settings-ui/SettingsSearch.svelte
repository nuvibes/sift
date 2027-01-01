<script lang="ts">
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { matches } from '$lib/shell/shortcuts';

	interface Props {
		typed?: string;
		activeId?: string;
		label?: string;
		landed?: string;
	}

	let { typed = $bindable(''), activeId, label = 'Search settings', landed }: Props = $props();

	const said = $derived(landed === undefined ? label : `Opened ${landed}`);

	let wrap = $state<HTMLElement | null>(null);
	const box = () => wrap?.querySelector('input') ?? null;

	function claimFind(event: KeyboardEvent) {
		if (!matches(event, 'app.search')) return;
		event.preventDefault();
		box()?.focus();
		box()?.select();
	}
</script>

<svelte:document onkeydown={claimFind} />

<div bind:this={wrap} class:landed={landed !== undefined}>
	<Tooltip label={said} stretch>
		<NarrowBox
			{label}
			inset="row"
			aria-activedescendant={activeId}
			placeholder={said}
			spellcheck="false"
			bind:value={typed}
		/>
	</Tooltip>
	<span class="unseen" aria-live="polite">{landed === undefined ? '' : said}</span>
</div>

<style>
	.landed :global(.narrow) {
		animation: sift-found var(--dur-ambient) var(--ease);
	}

	.landed :global(.narrow) {
		text-overflow: ellipsis;
	}
</style>
