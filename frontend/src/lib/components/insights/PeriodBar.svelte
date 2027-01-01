<script lang="ts">
	import type { Snippet } from 'svelte';
	import { goto } from '$app/navigation';

	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import {
		addressOf,
		stepsFrom,
		tabsFor,
		type InsightsPage,
		type Place
	} from '$lib/components/insights/period';
	import { INSIGHTS_WORDS } from '$lib/components/insights/words';
	import { calendarDay } from '$lib/shell/when';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		place: Place;
		answer: InsightsPage | null;
		loading: boolean;
		path: string;
		after?: Snippet;
	}

	let { place, answer, loading, path, after }: Props = $props();

	const tabs = $derived(tabsFor(place, path));
	const steps = $derived(answer && !loading ? stepsFrom(answer) : { earlier: null, later: null });
	const days = $derived(
		answer === null
			? ''
			: answer.from === answer.to
				? calendarDay(answer.from)
				: `${calendarDay(answer.from)} — ${calendarDay(answer.to)}`
	);

	function go(to: Place | null) {
		if (to) void goto(addressOf(to, path));
	}
</script>

<div class="periods">
	<div class="tabs"><Tabs {tabs} current={place.period} label={INSIGHTS_WORDS.periods} /></div>
	{#if place.period !== 'all'}
		<div class="steps">
			<Tooltip label={INSIGHTS_WORDS.earlier}>
				<Button
					icon="chevron_left"
					tone="ghost"
					aria-label={INSIGHTS_WORDS.earlier}
					disabled={momentary(steps.earlier === null)}
					onclick={() => go(steps.earlier)}
				/>
			</Tooltip>
			<span class="days" class:stale={loading} aria-live="polite">{days}</span>
			<Hint
				heading={INSIGHTS_WORDS.later}
				sentence={answer?.today_is_live && !loading ? GREYED.reachesToday : ''}
			>
				<Button
					icon="chevron_right"
					tone="ghost"
					aria-label={INSIGHTS_WORDS.later}
					disabled={steps.later === null}
					onclick={() => go(steps.later)}
				/>
			</Hint>
		</div>
	{:else if days}
		<span class="days">{days}</span>
	{/if}
	{#if after}<div class="after">{@render after()}</div>{/if}
</div>

<style>
	.periods {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-4);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.periods {
			row-gap: var(--space-4);
		}
	}

	.steps {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.days {
		font: var(--text-label);
		color: var(--sift-ink-2);
		white-space: nowrap;
	}

	.after {
		margin-inline-start: auto;
	}

	.tabs,
	.after {
		align-self: baseline;
	}

	.stale {
		opacity: 0.55;
		transition: opacity var(--dur-instant) var(--ease);
	}
</style>
