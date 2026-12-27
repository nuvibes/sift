<script lang="ts">
	/* How many sign-ins were refused this week, and whether any had the right password. */
	/* LIVE: nothing moves it (read as the pane opens; no bell rings for a refused sign-in) */
	import { onMount } from 'svelte';
	import { FirstFew, Fold, Problem, ShowMore } from '$lib/components/common';
	import { api } from '$lib/api/client';
	import type { FailedSignIns } from '$lib/api/door';
	import { onRecord, sayAgo, span } from '$lib/shell/when';
	import FactRow from './FactRow.svelte';
	import { FAILED } from './Privacy.search';

	let found = $state<FailedSignIns | null>(null);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);

	const HOUR_SECONDS = 3600;
	const hours = $derived(found?.outside_hours ?? []);
	const steps = new FirstFew(() => hours.length);

	onMount(async () => {
		try {
			found = await api.get<FailedSignIns>('/auth/failed');
		} catch (error) {
			[loadFailed, failure] = [true, error];
		}
	});
</script>

<!-- The total stands in the control column; where they came from and the warning under it. -->
{#snippet said()}
	{#if found}
		{#if hours.length === 1}
			<span>
				{FAILED.outsideInOneHour(found.outside, onRecord(hours[0].at, { inline: true }))}
			</span>
		{:else if hours.length > 1}
			<span>{FAILED.outside(found.outside)}</span>
			<Fold summary={FAILED.which}>
				<ul>
					{#each steps.of(hours) as one (one.at)}
						<li>{FAILED.hour(span(one.at, one.at + HOUR_SECONDS), one.tries)}</li>
					{/each}
				</ul>
				<ShowMore of={steps} noun="hours" />
			</Fold>
		{/if}
		{#if found.password_right > 0}
			<span class="caution">{FAILED.passwordKnown(found.password_right)}</span>
		{/if}
	{/if}
{/snippet}

{#if loadFailed}
	<Problem {failure} message={FAILED.unread} />
{:else if found}
	<FactRow
		label={FAILED.name}
		help={found.last_at === null
			? FAILED.help
			: FAILED.last(sayAgo(found.last_at, Date.now() / 1000))}
		fact={FAILED.count(found.tries)}
		foot={found.outside > 0 || found.password_right > 0 ? said : undefined}
	/>
{/if}

<style>
	ul {
		display: grid;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	/* Read twice: somebody had the password. */
	.caution {
		color: var(--sift-warn);
	}
</style>
