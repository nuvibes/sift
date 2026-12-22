<script lang="ts" module>
	import { LABELS } from '$lib/components/common/Badge.svelte';

	export const RUNNING_WORDS = {
		heading: LABELS.running,
		help: "Go back to a swap you opened in this browser that hasn't ended.",
		none: 'No swap is in progress.',
		started: 'A swap you started',
		joined: 'A swap you joined',
		forToken: 'Waiting for the other person to join with your token.',
		goOn: 'Open the swap to continue.',
		open: 'Open the swap'
	} as const;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it reads this install's real swaps. */
	/*
	 * The swaps opened here that have not ended, each a way back to its screen. The ids are this
	 * browser's (`$lib/swap/opened`); one that has ended or gone is dropped from them.
	 */
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { isMissing } from '$lib/api/client';
	import { Button, Empty, LabelledRow, SectionHeading } from '$lib/components/common';
	import { WalkingPace, jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { forgetOpened, openedSwaps } from '$lib/swap/opened';
	import { swapHref, SWAPS_SECTION } from '$lib/swap/swaps-page';
	import { deviceWords } from './manifest';
	import { cutOffWords, isLive, readSession, type SwapSession } from './swap';

	let running = $state<SwapSession[] | null>(null);

	async function one(id: string): Promise<SwapSession | null> {
		try {
			const read = await readSession(id);
			if (isLive(read)) return read;
			forgetOpened(id);
		} catch (error) {
			if (isMissing(error)) forgetOpened(id);
			// Otherwise out of reach for now: asked again at the next bell.
		}
		return null;
	}

	async function read(): Promise<void> {
		const found = await Promise.all(openedSwaps().map(one));
		running = found.filter((session): session is SwapSession => session !== null);
	}

	onMount(() => void read());
	/* A swap moving on or ending is a task changing. */
	whenChanged(jobChanges, new WalkingPace(read));

	function nameOf(session: SwapSession): string {
		return (
			deviceWords(session.peer_name, session.peer_device) ??
			(session.role === 'host' ? RUNNING_WORDS.started : RUNNING_WORDS.joined)
		);
	}

	function doing(session: SwapSession): string {
		if (session.state === 'cut_off') return cutOffWords(session);
		if (session.state === 'transferring') return LABELS.running;
		if (session.state === 'waiting' && session.role === 'host') return RUNNING_WORDS.forToken;
		return RUNNING_WORDS.goOn;
	}
</script>

<section>
	<SectionHeading id={SWAPS_SECTION.running}>{RUNNING_WORDS.heading}</SectionHeading>
	<p class="lede">{RUNNING_WORDS.help}</p>
	{#if running === null}
		<Empty busy scope="block">{RUNNING_WORDS.heading}</Empty>
	{:else if running.length === 0}
		<Empty icon="swap_horiz" scope="block">{RUNNING_WORDS.none}</Empty>
	{:else}
		{#each running as session (session.id)}
			<LabelledRow label={nameOf(session)} help={doing(session)}>
				<Button tone="primary" onclick={() => void goto(swapHref(session.id))}>
					{RUNNING_WORDS.open}
				</Button>
			</LabelledRow>
		{/each}
	{/if}
</section>

<style>
	.lede {
		margin: 0 0 var(--space-2);
		max-inline-size: var(--reading-measure);
		line-height: 1.5;
	}
</style>
