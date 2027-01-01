<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { LOOP_SAVES, QUALITY_CHOOSES, RANDOM_OPENS, sentenceOf } from '$lib/tips/hints';
	import { ACTS } from '$lib/player/acts';
	import type { PlaybackPlan, Quality } from '$lib/player/playback';
	import ClipButton from './ClipButton.svelte';
	import RunControls from './RunControls.svelte';
	import ScreenshotButton from './ScreenshotButton.svelte';
	import type { getStage } from './stage.svelte';
	import type { RepeatControl, ShuffleControl } from './Transport.svelte';

	interface Props {
		watching: string;
		id: string;
		video: HTMLVideoElement | null;
		frame: ReturnType<typeof getStage>;
		plan: PlaybackPlan | null;
		chosen: Quality | null;
		choosable: boolean;
		canOpen: boolean;
		abLabel: string;
		looping: boolean;
		savable: boolean;
		saving: boolean;
		keepOpen: boolean;
		shotOpen: boolean;
		qualityOpen: boolean;
		statsOpen: boolean;
		onquality: (quality: Quality) => void;
		onrandom: () => void;
		repeat: RepeatControl;
		shuffle: ShuffleControl;
		onmark: () => void;
		onsave: () => void;
		onhold: (event?: PointerEvent) => void;
		onrelease: () => void;
	}

	let {
		watching,
		id,
		video,
		frame,
		plan,
		chosen,
		choosable,
		canOpen,
		abLabel,
		looping,
		savable,
		saving,
		keepOpen = $bindable(),
		shotOpen = $bindable(),
		qualityOpen = $bindable(),
		statsOpen = $bindable(),
		onquality,
		onrandom,
		repeat,
		shuffle,
		onmark,
		onsave,
		onhold,
		onrelease
	}: Props = $props();

	const qualityLabel = $derived(choosable ? ACTS.quality : 'This file only has one quality');
	const randomLabel = $derived(canOpen ? ACTS.randomize : "You can't open a random file from here");
	const saveLabel = $derived(
		savable
			? ACTS.saveLoop
			: saving
				? 'Saving the Loop'
				: 'Set the start and end of a loop to save it'
	);
</script>

<ClipButton
	of={watching}
	playhead={() => video?.currentTime ?? 0}
	bind:open={keepOpen}
	portalTo={frame?.isFullscreen ? frame.element : null}
/>

<ScreenshotButton
	{video}
	of={id}
	bind:open={shotOpen}
	stage={frame?.element ?? null}
	portalTo={frame?.isFullscreen ? frame.element : null}
/>

<MenuButton
	label={ACTS.quality}
	side="top"
	bind:open={qualityOpen}
	portalTo={frame?.isFullscreen ? frame.element : null}
	disabled={!choosable}
>
	{#snippet trigger({ props })}
		<Hint
			heading={ACTS.quality}
			sentence={choosable ? QUALITY_CHOOSES : sentenceOf(qualityLabel)}
			placement="top"
		>
			<Button
				{...props}
				tone="ghost"
				icon="video_settings"
				aria-label={qualityLabel}
				disabled={!choosable}
				pressed={choosable && qualityOpen}
			/>
		</Hint>
	{/snippet}
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div class="qualities" onpointerenter={onhold} onpointermove={onhold} onpointerleave={onrelease}>
		{#each plan?.qualities ?? [] as quality (quality.url)}
			<ContextMenuItem
				label={`${quality.label}${quality.detail ? ` (${quality.detail})` : ''}`}
				oneOf
				checked={(chosen?.url ?? plan?.url) === quality.url}
				onselect={() => onquality(quality)}
			/>
		{/each}
	</div>
</MenuButton>

<Hint
	heading={ACTS.randomize}
	sentence={canOpen ? RANDOM_OPENS : sentenceOf(randomLabel)}
	placement="top"
>
	<Button
		tone="ghost"
		icon="casino"
		aria-label={randomLabel}
		disabled={!canOpen}
		onclick={onrandom}
	/>
</Hint>

<RunControls {repeat} {shuffle} keyboard="player" />

<Tooltip label={abLabel} placement="top">
	<Button
		tone="ghost"
		icon="all_inclusive"
		aria-label={abLabel}
		pressed={looping}
		onclick={onmark}
	/>
</Tooltip>

<Hint
	heading={ACTS.saveLoop}
	sentence={savable ? LOOP_SAVES : sentenceOf(saveLabel)}
	placement="top"
>
	<Button
		tone="ghost"
		icon="bookmark_add"
		aria-label={saveLabel}
		disabled={!savable}
		onclick={onsave}
	/>
</Hint>

<Tooltip label={ACTS.stats} placement="top">
	<Button
		tone="ghost"
		icon="cognition_2"
		aria-label={ACTS.stats}
		pressed={statsOpen}
		onclick={() => (statsOpen = !statsOpen)}
	/>
</Tooltip>

<style>
	.qualities {
		display: grid;
	}
</style>
