<script lang="ts">
	/* NOT ON THE GALLERY: it reads and starts real swaps. */
	/*
	 * Swap again with one device: the way and the offer of the last swap with it, started at once
	 * when they are whole (`againReady`), for that device only. Where something is missing (a
	 * single file was all it offered, or the tunnel is gone) Start opens on that way, for the rest.
	 */
	import { onMount } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import { Empty, Problem } from '$lib/components/common';
	import StartSwap from './StartSwap.svelte';
	import { againReady, startSwap, swapAgainOf, type SwapAgain, type SwapStarted } from './swap';

	interface Props {
		device: string;
		onstarted: (started: SwapStarted) => void;
	}

	let { device, onstarted }: Props = $props();

	let again = $state<SwapAgain | null>(null);
	let problem = $state<string | null>(null);
	let reading = $state(true);

	onMount(() => void begin());

	async function begin(): Promise<void> {
		try {
			const read = await swapAgainOf(device);
			if (againReady(read)) {
				const { chosen, tunnel_id: tunnel, dest_folder_id: folder, way } = read;
				onstarted(await startSwap(chosen, tunnel, true, folder ?? null, way, read.device));
				return;
			}
			again = read;
		} catch (error) {
			problem =
				error instanceof ApiError
					? (error.detail ?? error.message)
					: "The swap couldn't start. Try again.";
		} finally {
			reading = false;
		}
	}
</script>

<Problem message={problem} />
{#if again}
	<StartSwap {again} {onstarted} />
{:else if reading}
	<Empty busy scope="block">Starting the swap</Empty>
{/if}
