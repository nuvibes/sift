<script lang="ts">
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { clearPicks, picksOf } from '$lib/components/entity/picks';
	import { counted } from '$lib/entity/entity-counts';

	const picks = $derived(picksOf(page.url));
	const count = $derived(picks.length);

	const said = $derived(picks.map((one) => one.name).join(', '));

	function clear() {
		void goto(clearPicks(page.url), { replace: true, reset: false });
	}
</script>

{#if count > 0}
	<span class="picked-filter">
		<Tooltip label={`The files are filtered to all of: ${said}`} placement="bottom">
			<Button tone="ghost" icon="close" onclick={clear}>
				Clear picks <span class="count">{counted(count)}</span>
			</Button>
		</Tooltip>
	</span>
{/if}

<style>
	.picked-filter {
		display: inline-flex;
		align-items: center;
		margin-inline-start: var(--space-3);
	}

	.count {
		font-variant-numeric: tabular-nums;
	}
</style>
