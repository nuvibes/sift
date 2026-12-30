<script lang="ts">
	/* Why a run failed: two lines of it, and a press for the rest where there is more. */
	import type { Snippet } from 'svelte';

	import { Button } from '$lib/components/common';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { COPY } from './JobsScreen.search';

	interface Props {
		/** What the run was on, for the press's name. */
		of: string;
		/** The tool's own words, on the hover. */
		hover?: string | null;
		children: Snippet;
	}

	let { of: subject, hover = null, children }: Props = $props();

	let text = $state<HTMLElement>();
	let open = $state(false);
	let cut = $state(false);

	/* Only the drawn text says whether two lines hold it, so it is asked at every width. */
	$effect(() => {
		if (!text || open) return;
		const drawn = text;
		const seen = new ResizeObserver(() => (cut = drawn.scrollHeight > drawn.clientHeight + 1));
		seen.observe(drawn);
		return () => seen.disconnect();
	});

	const press = $derived(open ? COPY.list.showLess : COPY.list.showMore);
</script>

{#snippet words()}
	<span class="why" class:open bind:this={text}>{@render children()}</span>
{/snippet}

<div class="failed-why">
	{#if hover}<Tooltip label={hover}>{@render words()}</Tooltip>{:else}{@render words()}{/if}
	{#if cut}
		<Button
			tone="link"
			aria-expanded={open}
			aria-label={COPY.list.whyFailed(press, subject)}
			onclick={() => (open = !open)}
		>
			{press}
		</Button>
	{/if}
</div>

<style>
	.failed-why {
		min-inline-size: 0;
	}

	.why {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		overflow: hidden;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
	}

	.why.open {
		display: block;
	}
</style>
