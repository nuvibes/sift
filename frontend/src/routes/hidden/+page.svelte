<script lang="ts">
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import { onMount, untrack } from 'svelte';
	import { page } from '$app/state';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { HIDDEN_REACH } from '$lib/library/sharing-marks';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import UnlockButton from '$lib/components/vault/UnlockButton.svelte';
	import { vault, vaultPrompt } from '$lib/shell/vault.svelte';

	$effect(() => {
		if (vault.loaded && !vault.pinSet) vaultPrompt.ask();
	});

	let unread = $state(false);
	onMount(() => {
		if (!vault.loaded) vault.load().catch(() => (unread = true));
	});

	const QUERY = { hidden: 'true' };

	let term = $state(wordsIn(page.url));
	const words = new WallWords();
	const typedHere = $derived(wordsIn(page.url));
	$effect(() => {
		const arrived = typedHere;
		untrack(() => {
			if (words.echoed(arrived)) return;
			term = arrived;
		});
	});

	const empty = 'No hidden files yet.';
</script>

<svelte:head><title>Hidden</title></svelte:head>

{#if vault.unlocked}
	<AssetGrid
		query={QUERY}
		icon="visibility_off"
		title="Hidden"
		empty={emptyWallSays('hidden files', typedHere, false, empty)}
		pinnable
	>
		{#snippet tools()}
			<WallControls
				noun="file"
				plural="hidden files"
				bind:term
				onsettled={(typed) => words.write(page.url, typed)}
			/>
			<UnlockButton />
		{/snippet}
	</AssetGrid>
{:else}
	<PageFrame>
		{#snippet header()}
			<PageHeader title="Hidden" icon="visibility_off" />
		{/snippet}
		{#if vault.loaded}
			<Empty scope="page" icon="lock">
				{#if vault.pinSet}
					Enter your PIN to see your hidden files.
				{:else}
					Hidden keeps files off your screen until you enter your PIN. Create a PIN to start hiding
					files.
				{/if}
				{#snippet action()}
					<UnlockButton />
				{/snippet}
				{#snippet note()}{HIDDEN_REACH}{/snippet}
			</Empty>
		{:else if unread}
			<Problem message="Sift couldn't load Hidden. Reload the page to try again." />
		{:else}
			<Empty scope="page" busy>Loading Hidden</Empty>
		{/if}
	</PageFrame>
{/if}
