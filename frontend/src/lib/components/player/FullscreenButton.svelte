<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { ACTS, keyOf, type Keyboard } from '$lib/player/acts';
	import { getStage } from './stage.svelte';

	const frame = getStage();

	let { keyboard }: { keyboard: Keyboard } = $props();
	const isFullscreen = $derived(frame?.isFullscreen ?? false);
</script>

{#if frame}
	<Tooltip
		label={isFullscreen ? ACTS.leaveFullScreen : ACTS.fullScreen}
		shortcut={keyOf(isFullscreen ? 'leaveFullScreen' : 'fullScreen', keyboard)}
	>
		<Button
			tone="ghost"
			icon={isFullscreen ? 'fullscreen_exit' : 'fullscreen'}
			aria-label={isFullscreen ? ACTS.leaveFullScreen : ACTS.fullScreen}
			onclick={() => frame.toggleFullscreen()}
		/>
	</Tooltip>
{/if}
