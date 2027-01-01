<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Separator from '$lib/components/common/Separator.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import PlayerBar from './PlayerBar.svelte';
	import { run } from '$lib/player/run.svelte';
	import { dwell } from '$lib/player/dwell.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { ACTS } from '$lib/player/acts';
	import { sentenceOf } from '$lib/tips/hints';

	interface Props {
		onnext?: () => void;
		onprevious?: () => void;
	}

	let { onnext, onprevious }: Props = $props();

	const HIDDEN = 'This file is hidden';
</script>

{#snippet hiddenTrailing()}
	<Separator vertical />
	{#if !phoneWidth.yes}
		<Hint heading={ACTS.audioPlayer} sentence={sentenceOf(HIDDEN)}>
			<Button tone="ghost" icon="cadence" aria-label={HIDDEN} disabled />
		</Hint>
	{/if}
	<Hint heading={ACTS.miniPlayer} sentence={sentenceOf(HIDDEN)}>
		<Button tone="ghost" icon="picture_in_picture" aria-label={HIDDEN} disabled />
	</Hint>
	<Hint heading={ACTS.fullScreen} sentence={sentenceOf(HIDDEN)}>
		<Button tone="ghost" icon="fullscreen" aria-label={HIDDEN} disabled />
	</Hint>
{/snippet}
<div class="concealed">
	<Empty scope="block" icon="visibility_off">
		This file is hidden. Unlock Hidden with your PIN to see it.
	</Empty>
</div>
<PlayerBar
	position={0}
	duration={0}
	onseek={() => {}}
	seekable={false}
	seekWhy={sentenceOf(HIDDEN)}
	sound={false}
	soundWhy={HIDDEN}
	playing={false}
	playable={false}
	playWhy={HIDDEN}
	timed={false}
	onplay={() => {}}
	onback={onprevious}
	onforward={onnext}
	shuffle={{ on: run.shuffle, onpress: () => {}, why: HIDDEN }}
	repeat={{ mode: dwell.mode, onpress: () => {}, why: HIDDEN }}
	keyboard="picture"
	muted={true}
	volume={0}
	onmute={() => {}}
	onvolume={() => {}}
	trayWhy={HIDDEN}
	trailing={hiddenTrailing}
/>

<style>
	.concealed {
		display: grid;
		place-items: center;
		block-size: 100%;
	}
</style>
