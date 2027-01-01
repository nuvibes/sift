<script module lang="ts">
	export const NOTHING_BEFORE = 'This is the first file';
	export const NOTHING_AFTER = 'This is the last file';
</script>

<script lang="ts">
	import Hint from '$lib/components/common/Hint.svelte';
	import { sentenceOf } from '$lib/tips/hints';
	import Button from '$lib/components/common/Button.svelte';
	import { ACTS, keyOf, type Keyboard } from '$lib/player/acts';
	import { loopModeIcon, loopModeLabel, loopRepeats, type LoopMode } from '$lib/player/loop-modes';

	export interface ShuffleControl {
		on: boolean;
		onpress: () => void;
		why?: string;
	}

	export interface RepeatControl {
		mode: LoopMode;
		onpress: () => void;
		why?: string;
	}

	interface Props {
		playing: boolean;
		onplay?: () => void;
		playable?: boolean;
		playWhy?: string;
		onback?: () => void;
		onforward?: () => void;
		backLabel?: string;
		forwardLabel?: string;
		backWhy?: string;
		forwardWhy?: string;
		shuffle?: ShuffleControl;
		repeat?: RepeatControl;
		playOnly?: boolean;
		steps?: boolean;
		keyboard?: Keyboard | null;
		aims?: Record<string, (() => void) | undefined>;
	}

	let {
		playing,
		onplay,
		playable = true,
		playWhy,
		onback,
		onforward,
		backLabel,
		forwardLabel,
		backWhy,
		forwardWhy,
		shuffle,
		repeat,
		playOnly = false,
		steps = true,
		keyboard = 'player',
		aims = {}
	}: Props = $props();

	const playWords = $derived(
		playable ? (playing ? ACTS.pause : ACTS.play) : (playWhy ?? NOTHING_AFTER)
	);
	const repeatWords = $derived(repeat ? (repeat.why ?? loopModeLabel(repeat.mode)) : '');
	const shuffleWords = $derived(shuffle?.why ?? ACTS.shuffle);
	const backWords = $derived(onback ? (backLabel ?? ACTS.previous) : (backWhy ?? NOTHING_BEFORE));
	const forwardWords = $derived(
		onforward ? (forwardLabel ?? ACTS.next) : (forwardWhy ?? NOTHING_AFTER)
	);
</script>

<div class="transport">
	{#if !playOnly && repeat}
		<Hint heading={loopModeLabel(repeat.mode)} sentence={repeat.why ? sentenceOf(repeat.why) : ''}>
			<Button
				{...aims}
				tone="ghost"
				icon={loopModeIcon(repeat.mode)}
				aria-label={repeatWords}
				pressed={loopRepeats(repeat.mode)}
				disabled={repeat.why !== undefined}
				onclick={repeat.onpress}
			/>
		</Hint>
	{/if}

	{#if !playOnly && steps}
		<Hint
			heading={backLabel ?? ACTS.previous}
			sentence={onback ? '' : sentenceOf(backWhy ?? NOTHING_BEFORE)}
			shortcut={onback && keyboard ? keyOf('previous', keyboard) : undefined}
		>
			<Button
				{...aims}
				tone="ghost"
				icon="skip_previous"
				aria-label={backWords}
				disabled={!onback}
				onclick={onback}
			/>
		</Hint>
	{/if}

	<Hint
		heading={playing ? ACTS.pause : ACTS.play}
		sentence={playable ? '' : sentenceOf(playWhy ?? NOTHING_AFTER)}
		shortcut={playable && keyboard ? keyOf(playing ? 'pause' : 'play', keyboard) : undefined}
	>
		<Button
			{...aims}
			tone="ghost"
			class="play"
			iconSize={28}
			icon={playable && playing ? 'pause' : 'play_arrow'}
			aria-label={playWords}
			disabled={!playable}
			onclick={onplay}
		/>
	</Hint>

	{#if !playOnly && steps}
		<Hint
			heading={forwardLabel ?? ACTS.next}
			sentence={onforward ? '' : sentenceOf(forwardWhy ?? NOTHING_AFTER)}
			shortcut={onforward && keyboard ? keyOf('next', keyboard) : undefined}
		>
			<Button
				{...aims}
				tone="ghost"
				icon="skip_next"
				aria-label={forwardWords}
				disabled={!onforward}
				onclick={onforward}
			/>
		</Hint>
	{/if}

	{#if !playOnly && shuffle}
		<Hint
			heading={ACTS.shuffle}
			sentence={shuffle.why ? sentenceOf(shuffle.why) : ''}
			shortcut={shuffle.why || !keyboard ? undefined : keyOf('shuffle', keyboard)}
		>
			<Button
				{...aims}
				tone="ghost"
				icon="shuffle"
				aria-label={shuffleWords}
				pressed={shuffle.on}
				disabled={shuffle.why !== undefined}
				onclick={shuffle.onpress}
			/>
		</Hint>
	{/if}
</div>

<style>
	.transport {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-1);
		flex: none;
	}

	.transport :global(.btn.play.play) {
		inline-size: var(--touch-target);
		block-size: var(--touch-target);
		color: var(--sift-ink);
	}
</style>
