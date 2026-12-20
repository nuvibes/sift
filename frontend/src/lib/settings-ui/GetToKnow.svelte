<script lang="ts">
	/* Get to know Sift: the learning paths, each made of goals drawn from every part of the app,
	   and the tours, each started again from here. */
	import { goto } from '$app/navigation';
	import { Button, LabelledRow } from '$lib/components/common';
	import Path from '$lib/components/insights/Path.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { guide } from '$lib/tips/guide.svelte';
	import { TOURS, type Tour } from '$lib/tips/tours';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY } from './GetToKnow.search';

	const mine = $derived(
		TOURS.filter((one) => one.on && one.who === (session.isAdmin ? 'admin' : 'guest'))
	);

	async function again(tour: Tour): Promise<void> {
		guide.again(tour.id);
		await goto(tour.page);
		void guide.offer(tour.id);
	}
</script>

<p class="lede">{COPY.lede}</p>
<Path />

{#if mine.length > 0}
	<SettingGroup id="get-to-know.tours" heading={COPY.tours} help={COPY.toursHelp}>
		{#each mine as tour (tour.id)}
			<LabelledRow label={tour.name}>
				<Button onclick={() => void again(tour)}>{COPY.startAgain}</Button>
			</LabelledRow>
		{/each}
	</SettingGroup>
{/if}

<style>
	.lede {
		margin: 0 0 var(--space-6);
	}
</style>
