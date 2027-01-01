<script lang="ts">
	/* NOT ON THE GALLERY: its Start restarts a real tunnel with a listener and hands out a real token. */
	import { ApiError } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { Destinations } from '$lib/library/destinations.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import SendingWeight from './SendingWeight.svelte';
	import ShareBoxes from './ShareBoxes.svelte';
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
		chosen: Chosen[];
		onstarted: (started: SwapStarted) => void;
		way?: SwapWay;
		forDevice?: string | null;
	}

	let { chosen, onstarted, way = 'send', forDevice = null }: Props = $props();
	const both = $derived(way === 'exchange');
	const receives = $derived(way === 'receive');
	const takes = $derived(way !== 'send');
	let weight = $state<Weight | null>(null);
	const blocked = $derived(
		chosen.length > 0 && !receives ? startBlocked(weight, chosen, both) : null
	);
	const noun = $derived(both ? 'exchange' : 'Swap');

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

	async function start(): Promise<void> {
		if (chosen.length === 0 && !receives) {
			problem = 'Choose something to offer first.';
			return;
		}
		if (takes && !folderId) {
			folderProblem = 'Choose a folder for the files you receive.';
			return;
		}
		if (!tunnelId) {
			problem = `Select a tunnel for the ${noun}.`;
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

<div class="launch">
	{#if takes}
		<label class="named" for="swap-receive-folder">Save received files to</label>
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
		<ShareBoxes bind:on={shareBoxes} />
	{/if}

	{#if tunnels !== null && tunnels.length === 0}
		<p class="note">
			You need a tunnel for {both ? 'an exchange' : 'a Swap'}, so the other person can't see your IP
			address. Import one in Settings > Sites and Tunnels.
		</p>
		<div class="finish">
			<Button data-tip="swap-tunnel" onclick={() => openSettings('sites', 'sites.tunnels')}>
				Open Sites and Tunnels settings
			</Button>
		</div>
	{/if}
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

	.note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.named {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}

	.finish {
		display: flex;
		justify-content: flex-end;
	}

	.gone {
		display: none;
	}
</style>
