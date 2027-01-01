<script lang="ts">
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { followSettingsLink } from '$lib/settings-ui/settings-link';
	import { dayOf } from '$lib/shell/when';
	import type { PathGoal } from './your-path';

	interface Props {
		steps: readonly PathGoal[];
	}

	let { steps }: Props = $props();
</script>

<ul class="steps">
	{#each steps as step (step.id)}
		<li class:done={step.done}>
			<span class="mark">
				<Icon name={step.done ? 'check_circle' : 'chevron_right'} size={20} />
			</span>
			<div class="what">
				<a href={step.href} onclick={(event) => followSettingsLink(event, step.href)}>
					{step.title}
				</a>
				{#if !step.done}
					<p class="help"><HistorySentence pieces={step.help} /></p>
				{/if}
			</div>
			{#if step.done && step.done_at !== null}
				<span class="when">{dayOf(step.done_at)}</span>
			{/if}
		</li>
	{/each}
</ul>

<style>
	.steps {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	li {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: baseline;
		gap: var(--space-2);
	}

	.mark {
		align-self: start;
		color: var(--sift-ink-3);
	}

	.done .mark {
		color: var(--sift-ok);
	}

	.what {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	a {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.when {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		white-space: nowrap;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.steps {
			gap: 0;
		}

		a {
			display: inline-block;
			padding-block: calc((var(--touch-target) - 1lh) / 2);
		}
	}
</style>
