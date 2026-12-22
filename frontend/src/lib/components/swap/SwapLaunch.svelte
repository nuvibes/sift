<script lang="ts">
	/* NOT ON THE GALLERY: its Start restarts a real tunnel with a listener and hands out a real token. */
	/*
	 * How a swap goes out, and the press that starts it: whether stash-box ids travel, which tunnel
	 * it goes through, and Start.
	 *
	 * One component for both ways in, the Start a swap screen and swap mode's drawer, because what
	 * a swap is sent THROUGH is the same question whichever way its contents were chosen. Every
	 * tunnel is offered, each saying whether it can host: whether one can is only learned by
	 * starting a swap on it, so a tunnel nobody has tried is a real choice.
	 *
	 * Above Start, what the picks add up to (`SendingWeight`): the figure grows as things are picked
	 * in swap mode and stands on the Start a swap screen before the swap starts.
	 *
	 * ## Exchange
	 *
	 * With `way` 'exchange', the swap goes both ways: they offer too once they have joined, and what
	 * this side takes from them lands in a folder chosen here, from the same list Join a swap offers,
	 * with the sentence that says where in it. Start says what is missing when no folder is chosen.
	 * With 'receive', only they offer: nothing is chosen or weighed here, the same folder is asked
	 * for, and whether what is taken fits is weighed on this side once their offer is answered.
	 */
	import { ApiError } from '$lib/api/client';
	import { Button, Checkbox, Problem, Select, Hint } from '$lib/components/common';
	import { Destinations } from '$lib/library/destinations.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import SendingWeight from './SendingWeight.svelte';
	import SwapTunnelChooser from './SwapTunnelChooser.svelte';
	import {
		landingWords,
		startBlocked,
		startSwap,
		type Chosen,
		type SwapStarted,
		type SwapTunnel,
		type SwapWay
	} from './swap';
	import type { Weight } from './wire';

	interface Props {
		/** What the swap is built from. Start says what is missing when this is empty. */
		chosen: Chosen[];
		onstarted: (started: SwapStarted) => void;
		/** Send, Receive or Exchange: under the last two, what is taken from them lands in a
		 *  folder chosen here. */
		way?: SwapWay;
		/** Swap again: the one device that may join. */
		forDevice?: string | null;
	}

	let { chosen, onstarted, way = 'send', forDevice = null }: Props = $props();
	const both = $derived(way === 'exchange');
	const receives = $derived(way === 'receive');
	const takes = $derived(way !== 'send');
	/* What the server weighs the picks at, and whether that leaves anything to start. The reason is
	   the figure's own line just above Start (`sendingWords`), so it is said once. */
	let weight = $state<Weight | null>(null);
	const blocked = $derived(
		chosen.length > 0 && !receives ? startBlocked(weight, chosen, both) : null
	);
	/* What this form starts, in its words: under Exchange, every sentence says exchange. */
	const noun = $derived(both ? 'exchange' : 'swap');

	/* The folders received files can go in: read only for Receive and Exchange, so a swap that
	   only sends asks nothing it does not need. */
	const destinations = new Destinations();
	let folderId = $state('');
	let folderProblem = $state<string | undefined>(undefined);
	$effect(() => {
		if (takes) void destinations.load();
	});
	const folderName = $derived(
		destinations.placed.find((one) => one.value === folderId)?.label ?? null
	);

	let shareBoxes = $state(true);
	let tunnels = $state<SwapTunnel[] | null>(null);
	let tunnelId = $state('');
	const chosenTunnel = $derived(tunnels?.find((one) => one.id === tunnelId) ?? null);
	let problem = $state<string | null>(null);
	let busy = $state(false);

	/* The tunnels are the chooser's to read (`SwapTunnelChooser`), again whenever a setting moves;
	   they are bound here only to say when there are none. */

	async function start(): Promise<void> {
		if (chosen.length === 0 && !receives) {
			problem = 'Choose something to offer, then start.';
			return;
		}
		if (takes && !folderId) {
			folderProblem = 'Choose a folder to put received files in.';
			return;
		}
		if (!tunnelId) {
			problem = `Choose a tunnel for the ${noun} to go through.`;
			return;
		}
		busy = true;
		problem = null;
		folderProblem = undefined;
		try {
			onstarted(
				await startSwap(chosen, tunnelId, shareBoxes, takes ? folderId : null, way, forDevice)
			);
		} catch (error) {
			const words =
				error instanceof ApiError ? (error.detail ?? error.message) : `The ${noun} couldn't start.`;
			if (error instanceof ApiError && error.field === 'dest_folder_id') folderProblem = words;
			else problem = words;
		} finally {
			busy = false;
		}
	}
</script>

<!-- One block with its own spacing, so the tick, the tunnel and Start stand apart wherever this is
     drawn: in swap mode's drawer a group is a column with no gap, and the three touched. -->
<div class="launch">
	{#if takes}
		<label class="named" for="swap-receive-folder">Put received files in</label>
		<Select
			id="swap-receive-folder"
			bind:value={folderId}
			options={destinations.placed}
			placeholder="Choose a folder"
			invalid={folderProblem !== undefined}
			describedBy={folderProblem ? 'swap-receive-folder-error' : undefined}
		/>
		{#if folderProblem}
			<p class="error" id="swap-receive-folder-error" role="alert">{folderProblem}</p>
		{/if}
		{#if folderName}
			<p class="note">{landingWords(folderName, undefined, noun)}</p>
		{/if}
	{/if}
	{#if !receives}
		<span class="ticked">
			<Checkbox
				state={shareBoxes ? 'on' : 'off'}
				label="Share stash-box ids"
				onchange={(next) => (shareBoxes = next === 'on')}
			/>
			<span>Share stash-box ids</span>
		</span>
	{/if}

	{#if tunnels !== null && tunnels.length === 0}
		<p class="note">
			{both ? 'An exchange' : 'A swap'} goes through a tunnel, so the other person never sees your home's
			address. You don't have a tunnel yet, so import one in Settings > Sites and Tunnels.
		</p>
		<div class="finish">
			<Button data-tip="swap-tunnel" onclick={() => openSettings('sites', 'sites.tunnels')}>
				Open Sites and Tunnels settings
			</Button>
		</div>
	{/if}
	<!-- The first swap's tour points here, or at the press above while there is no tunnel. -->
	<div class:gone={tunnels !== null && tunnels.length === 0} data-tip="swap-tunnel">
		<SwapTunnelChooser
			side="host"
			bind:value={tunnelId}
			bind:tunnels
			onproblem={(words) => (problem = words)}
		/>
	</div>

	{#if !receives}
		<SendingWeight {chosen} {both} bind:weight tunnel={chosenTunnel} />
	{/if}

	<Problem message={problem} />

	<div class="finish">
		<Hint onlyWhy heading="Start" sentence={blocked ?? ''}>
			<Button
				tone="primary"
				data-tip="swap-start"
				{busy}
				disabled={blocked !== null}
				onclick={() => void start()}
			>
				Start
			</Button>
		</Hint>
	</div>
</div>

<style>
	.launch {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.ticked {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.named {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	/* A field's error, as `Field` draws one. */
	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}

	.finish {
		display: flex;
		justify-content: flex-end;
	}

	/* No tunnels: the sentence above says so, and a chooser with nothing in it would say it twice. */
	.gone {
		display: none;
	}
</style>
