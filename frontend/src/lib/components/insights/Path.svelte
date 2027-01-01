<script lang="ts">
	/* NOT ON THE GALLERY: it fetches on mount, so an entry for it would draw whatever the library happened to hold rather than a fixed example. */
	import { onMount } from 'svelte';

	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import PathSteps from './PathSteps.svelte';
	import { celebrate, pathProgress, readPath, type PathAnswer } from './your-path';

	let answer = $state<PathAnswer | null>(null);
	let failed = $state(false);
	let failure: unknown = $state(null);

	onMount(() => {
		let here = true;
		readPath()
			.then((found) => {
				if (!here) return;
				answer = found;
				celebrate(found);
			})
			.catch((error: unknown) => {
				if (here) [failed, failure] = [true, error];
			});
		return () => {
			here = false;
		};
	});
</script>

{#if answer}
	<div class="paths">
		{#each answer.paths as path (path.id)}
			{@const done = path.goals.filter((goal) => goal.done).length}
			<section class="path" aria-labelledby="path-{path.id}">
				<SectionHeading id="path-{path.id}">{path.title}</SectionHeading>
				<p class="sentence"><HistorySentence pieces={path.sentence} /></p>
				<div class="progress">
					<ProgressBar value={done} max={path.goals.length} label={path.title} />
					<span class="count">{pathProgress(path)}</span>
				</div>
				<PathSteps steps={path.goals} />
			</section>
		{/each}
	</div>
{:else if failed}
	<Problem {failure} message="Sift couldn't load Get to know Sift. Try again in a moment." />
{:else}
	<Skeleton lines={3} />
{/if}

<style>
	.paths {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}

	.path {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.sentence {
		margin: 0;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.progress {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: var(--space-3);
	}

	.count {
		font: var(--text-body-sm);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-3);
	}
</style>
