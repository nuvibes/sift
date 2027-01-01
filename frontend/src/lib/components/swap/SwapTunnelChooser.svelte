<script lang="ts">
	/* NOT ON THE GALLERY: it reads this install's real tunnels and the default chosen in its settings. */
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { fetchSettingValues } from '$lib/settings-ui/settings';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import ExitAddress from '$lib/settings-ui/ExitAddress.svelte';
	import { addressPhrase } from '$lib/settings-ui/tunnels-state.svelte';
	import {
		canHostWords,
		DEFAULT_TUNNEL_KEY,
		defaultCannotHost,
		swapTunnels,
		type SwapTunnel
	} from './swap';

	interface Props {
		side: 'host' | 'guest';
		value: string;
		tunnels?: SwapTunnel[] | null;
		onproblem?: (words: string) => void;
		error?: string;
	}

	let {
		side,
		value = $bindable(''),
		tunnels = $bindable(null),
		onproblem = undefined,
		error = undefined
	}: Props = $props();

	const options = $derived(
		(tunnels ?? []).map((one) => ({
			value: one.id,
			label: one.name,
			detail: side === 'host' ? canHostWords(one.can_host) : undefined
		}))
	);
	const chosen = $derived((tunnels ?? []).find((one) => one.id === value) ?? null);

	let usual = $state<SwapTunnel | null>(null);
	const passedOver = $derived(
		side === 'host' && usual && usual.can_host === false && chosen && chosen.id !== usual.id
			? defaultCannotHost(usual.name, chosen.name)
			: null
	);

	async function read(): Promise<void> {
		const defaults = fetchSettingValues().catch(() => new Map<string, unknown>());
		let read: SwapTunnel[];
		try {
			read = await swapTunnels();
		} catch {
			tunnels = [];
			onproblem?.("Sift couldn't load your tunnels. Reload the page to try again.");
			return;
		}
		tunnels = read;
		const remembered = String((await defaults).get(DEFAULT_TUNNEL_KEY) ?? '');
		usual = read.find((one) => one.id === remembered) ?? null;
		if (read.some((one) => one.id === value)) return;
		const mine = usual && (side === 'guest' || usual.can_host !== false) ? usual : undefined;
		const first =
			mine ?? (side === 'host' ? read.find((one) => one.can_host === true) : undefined) ?? read[0];
		value = first ? first.id : '';
	}
	onMount(() => void read());
	whenChanged(settingChanges, () => void read());

	function chose(next: string): void {
		value = next;
	}
</script>

<div class="chooser">
	<label class="named" for="swap-tunnel-{side}">Tunnel</label>
	<Select
		id="swap-tunnel-{side}"
		{value}
		onValueChange={chose}
		{options}
		label="Tunnel"
		placeholder="Choose a tunnel"
		invalid={Boolean(error)}
		describedBy={error ? `swap-tunnel-${side}-error` : undefined}
	/>
	{#if error}
		<p class="error" id="swap-tunnel-{side}-error" role="alert">{error}</p>
	{/if}
	{#if passedOver}
		<p class="passed" role="status">{passedOver}</p>
	{/if}
	<div class="under">
		{#if chosen?.endpoint}
			<span class="server">
				Tunnel server
				<ExitAddress address={chosen.endpoint} what={addressPhrase(chosen.name)} />
			</span>
		{/if}
		<span class="link">
			<Button
				tone="ghost"
				aria-label="Open the tunnels in Sites and Tunnels"
				onclick={() => openSettings('sites', 'sites.tunnels')}
			>
				Open tunnel settings
			</Button>
		</span>
	</div>
</div>

<style>
	.chooser {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.named {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.passed {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}

	.under {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
	}

	.link {
		margin-inline-start: auto;
	}

	.server {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
