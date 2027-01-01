<script lang="ts">
	import KeyEcho from '$lib/components/common/KeyEcho.svelte';
	import { ACTS } from '$lib/player/acts';
	import { loopModeIcon, loopModeLabel, loopRepeats, type LoopMode } from '$lib/player/loop-modes';
	import { run } from '$lib/player/run.svelte';
	import type { Echo } from '$lib/theater/echoes';

	interface Props {
		watching: string;
		loop: LoopMode;
		abLabel: string;
		looping: boolean;
		repeatPresses: number;
		shufflePresses: number;
		loopPresses: number;
		keyed: Echo;
		keyedPresses: number;
	}

	let {
		watching,
		loop,
		abLabel,
		looping,
		repeatPresses,
		shufflePresses,
		loopPresses,
		keyed,
		keyedPresses
	}: Props = $props();
</script>

<div class="key-echoes">
	{#key watching}
		<KeyEcho
			icon={loopModeIcon(loop)}
			label={loopModeLabel(loop)}
			muted={!loopRepeats(loop)}
			press={repeatPresses}
		/>
		<KeyEcho
			icon="shuffle"
			label={run.shuffle ? ACTS.shuffle : 'In order'}
			muted={!run.shuffle}
			press={shufflePresses}
		/>
		<KeyEcho icon="all_inclusive" label={abLabel} muted={!looping} press={loopPresses} />
	{/key}
	<KeyEcho
		icon={keyed.icon}
		label={keyed.label}
		detail={keyed.detail}
		muted={keyed.muted}
		press={keyedPresses}
	/>
</div>

<style>
	.key-echoes {
		position: absolute;
		inset-block-start: var(--space-5);
		inset-inline-start: var(--space-5);
		z-index: 2;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		pointer-events: none;
	}
</style>
