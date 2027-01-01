<script lang="ts">
	import TabHold, { wallOfTab } from './TabHold.svelte';
	import TabHeldProbe from './TabHeldProbe.svelte';

	interface Props {
		tab: string;
		onwall: (tab: string, arrived: () => void) => void;
	}

	let { tab, onwall }: Props = $props();
</script>

<TabHold {tab} wallOf={wallOfTab}>
	{#snippet surface(drawn, arrived)}
		<div class="wall" data-tab={drawn} {@attach () => onwall(drawn, arrived)}>
			{drawn}<TabHeldProbe />
		</div>
	{/snippet}
</TabHold>
