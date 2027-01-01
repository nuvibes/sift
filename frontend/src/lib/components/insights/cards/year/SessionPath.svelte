<script lang="ts">
	import Avatar from '$lib/components/common/Avatar.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import { figureWords } from '$lib/components/insights/figures';
	import type { SessionPath } from '$lib/components/insights/cards/kinds';
	import { pictureOf } from '$lib/components/insights/cards/year/pictures';

	interface Props {
		path: SessionPath;
	}

	let { path }: Props = $props();

	const gapAt = $derived(path.more > 0 ? path.steps.length - 2 : -1);
</script>

<div class="session">
	<p class="title">How one session went</p>
	<div class="track">
		<span class="rail"></span>
		<ol class="path">
			{#each path.steps as step, index (index)}
				{@const picture = pictureOf(step.piece)}
				{#if index === gapAt}
					<li class="gap">
						<span class="node"><span class="dot"></span></span>
						{`${figureWords(path.more, 'count')} ${path.more === 1 ? 'more page' : 'more pages'}`}
					</li>
				{/if}
				<li class="step" class:ends={index === 0 || index === path.steps.length - 1}>
					{#if picture}
						<span class="node pictured">
							<Avatar
								src={picture}
								name={step.piece.text}
								shape="face"
								mark={step.piece.kind === 'site'}
								decorative
								lazy
							/>
						</span>
					{:else}
						<span class="node"><span class="dot"></span></span>
					{/if}
					<span class="name"><HistorySentence pieces={[step.piece]} /></span>
					<span class="after">
						{index === 0 ? 'Start' : `+${figureWords(step.after_ms, 'ms')}`}
					</span>
				</li>
			{/each}
		</ol>
	</div>
</div>

<style>
	.session {
		display: flex;
		flex: 1;
		flex-direction: column;
		justify-content: center;
		gap: var(--space-3);
		min-block-size: 0;
		overflow: hidden;
	}

	.title {
		margin: 0;
		font: var(--text-micro);
		letter-spacing: var(--tracking-micro);
		text-transform: uppercase;
		color: var(--sift-ink-2);
	}

	.track {
		position: relative;
		display: grid;
	}

	.rail {
		position: absolute;
		inset-block: var(--space-4);
		inset-inline-start: calc(var(--list-cover) / 2 - var(--chart-mark-gap) / 2);
		inline-size: var(--chart-mark-gap);
		background: var(--sift-accent-tint-2);
	}

	.path {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.step,
	.gap {
		position: relative;
		display: grid;
		grid-template-columns: var(--list-cover) minmax(0, 1fr) auto;
		align-items: center;
		gap: var(--space-3);
		min-inline-size: 0;
	}

	.node {
		display: grid;
		place-items: center;
		inline-size: var(--list-cover);
		aspect-ratio: 1;
	}

	.pictured {
		overflow: hidden;
		border-radius: 50%;
		background: var(--sift-accent-shade-2);
		box-shadow: var(--elev-2);
	}

	.pictured > :global(.avatar) {
		inline-size: 100%;
	}

	.dot {
		inline-size: var(--space-2);
		aspect-ratio: 1;
		border-radius: 50%;
		background: var(--sift-accent-tint-1);
	}

	.name {
		overflow: hidden;
		font: var(--text-body-sm);
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.ends .name {
		font: var(--text-h3);
	}

	.after,
	.gap {
		font: var(--text-label);
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
	}
</style>
