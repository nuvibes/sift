<script lang="ts">
	/* NOT ON THE GALLERY: it reads this install's real swap devices. */
	/*
	 * The Swap page's fourth door: the devices swapped with, the last first, a few, each with Swap
	 * again. The rest are under Settings > Swaps. Nothing is drawn when there are none, and a list
	 * that cannot be read is left out rather than block the other doors.
	 */
	import { onMount } from 'svelte';
	import { Button, Panel, SettingLink } from '$lib/components/common';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { sayWhen } from '$lib/shell/when';
	import { deviceWords } from './manifest';
	import { swapPartners, type SwapPartner } from './swap';

	interface Props {
		/** Swap again with this device. */
		onagain: (device: string) => void;
		/** How many are listed here. */
		few?: number;
	}

	let { onagain, few = 4 }: Props = $props();

	let partners = $state<SwapPartner[]>([]);
	let now = $state(Math.floor(Date.now() / 1000));

	function load(): void {
		swapPartners().then(
			(read) => {
				partners = read;
				now = Math.floor(Date.now() / 1000);
			},
			() => undefined
		);
	}

	onMount(load);
	/* A device named or forgotten in Settings shows here at once. */
	whenChanged(settingChanges, load);

	const listed = $derived(partners.slice(0, few));
</script>

{#if listed.length > 0}
	<Panel label="Swap again">
		<p class="door">
			Start a swap that only the device you choose can join, set up like your last swap with that
			device.
		</p>
		<ul class="again">
			{#each listed as partner (partner.device)}
				<li>
					<span class="who">
						<span class="name">{deviceWords(partner.name, partner.device) ?? partner.device}</span>
						<span class="when">Last swap {sayWhen(partner.last_at, now)}</span>
					</span>
					<Button onclick={() => onagain(partner.device)}>Swap again</Button>
				</li>
			{/each}
		</ul>
		{#if partners.length > listed.length}
			<p class="door">
				<SettingLink section="swaps">Every device you've swapped with</SettingLink>
			</p>
		{/if}
	</Panel>
{/if}

<style>
	.door {
		margin: 0;
	}

	.again {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.again li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
	}

	.who {
		display: flex;
		flex-direction: column;
	}

	.name {
		overflow-wrap: anywhere;
	}

	.when {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
