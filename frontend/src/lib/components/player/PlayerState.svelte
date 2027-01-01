<script lang="ts">
	import { untrack } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import type { PlaybackPlan } from '$lib/player/playback';
	import FileUnreachable from './FileUnreachable.svelte';

	interface Props {
		id: string;
		failed: boolean;
		scanQueued?: boolean;
		unasked: boolean;
		plan: PlaybackPlan | null;
		compact?: boolean;
		overridden: boolean;
		onretry: () => void;
		onoverride: () => void;
		onnoframe?: (without: boolean) => void;
	}

	let {
		id,
		failed,
		scanQueued = false,
		unasked,
		plan,
		compact = false,
		overridden,
		onretry,
		onoverride,
		onnoframe
	}: Props = $props();

	const noFrame = $derived(
		failed ||
			unasked ||
			(plan !== null && (plan.route === 'unread' || (!plan.streamable && !overridden)))
	);
	$effect(() => {
		const without = noFrame;
		untrack(() => onnoframe?.(without));
	});
</script>

{#if failed}
	<div class="over"><FileUnreachable {id} {scanQueued} {compact} /></div>
{:else if unasked}
	<div class="warning over">
		<Icon name="warning" size={20} label="" />
		<p>Sift couldn't start this file.</p>
		<Button tone="primary" onclick={onretry}>Try again</Button>
	</div>
{:else if !plan}
	<p class="note over">Loading&hellip;</p>
{:else if plan.route === 'unread'}
	<div class="warning over">
		<Icon name="schedule" size={20} label="" />
		<p>{plan.reason}</p>
	</div>
{:else if !plan.streamable && !overridden}
	<div class="warning over">
		<Icon name="warning" size={20} label="" />
		<p>{plan.reason}</p>
		<Button tone="primary" icon="play_arrow" onclick={onoverride}>Play anyway</Button>
	</div>
{/if}

<style>
	.over {
		position: absolute;
		inset: 0;
		z-index: 2;
		display: grid;
		align-content: center;
		justify-items: center;
		background: var(--sift-bg);
	}

	.warning {
		display: grid;
		justify-items: center;
		gap: var(--space-3);
		padding: var(--space-8) var(--space-4);
		text-align: center;
		color: var(--sift-ink-2);
	}

	.warning p {
		margin: 0;
		max-width: 46ch;
		font: var(--text-body);
	}

	.note {
		margin: 0;
		padding: var(--space-8);
		text-align: center;
		font: var(--text-body);
		color: var(--sift-ink-3);
	}
</style>
