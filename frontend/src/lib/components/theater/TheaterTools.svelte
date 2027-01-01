<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { showing } from '$lib/theater/wall.svelte';
	import { ACTS, keyOf } from '$lib/player/acts';

	interface Props {
		pauseToo?: boolean;
	}

	let { pauseToo = false }: Props = $props();

	const wall = $derived(showing.wall);
</script>

{#if wall}
	{#if pauseToo}
		<Tooltip
			label={wall.paused ? ACTS.playEverything : ACTS.pauseEverything}
			shortcut={keyOf(wall.paused ? 'playEverything' : 'pauseEverything', 'theater')}
		>
			<Button
				tone="ghost"
				icon={wall.paused ? 'autoplay' : 'autostop'}
				aria-label={wall.paused ? ACTS.playEverything : ACTS.pauseEverything}
				pressed={!wall.paused}
				onclick={() => wall.togglePause()}
			/>
		</Tooltip>
	{/if}
	<Tooltip
		label={wall.masterMuted ? ACTS.unmuteEverything : ACTS.muteEverything}
		shortcut={keyOf(wall.masterMuted ? 'unmuteEverything' : 'muteEverything', 'theater')}
	>
		<Button
			tone="ghost"
			icon={wall.masterMuted ? 'volume_off' : 'volume_up'}
			aria-label={wall.masterMuted ? ACTS.unmuteEverything : ACTS.muteEverything}
			pressed={wall.masterMuted}
			onclick={() => wall.toggleMaster()}
		/>
	</Tooltip>
{/if}
