<script lang="ts">
	/* NOT ON THE GALLERY: it reads and starts real swaps. */
	import { onMount } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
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
					: "The Swap couldn't start. Try again.";
		} finally {
			reading = false;
		}
	}
</script>

<Problem message={problem} />
{#if again}
	<StartSwap {again} {onstarted} />
{:else if reading}
	<Empty busy scope="block">Starting the Swap</Empty>
{/if}
