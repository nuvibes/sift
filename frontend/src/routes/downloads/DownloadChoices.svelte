<script lang="ts">
	import { onMount } from 'svelte';
	import Badge from '$lib/components/common/Badge.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import ExitAddress from '$lib/settings-ui/ExitAddress.svelte';
	import {
		Tunnels,
		addressOf,
		addressPhrase,
		type Tunnel
	} from '$lib/settings-ui/tunnels-state.svelte';

	interface Props {
		pastedSites?: readonly { key: string; name: string }[];
	}

	let { pastedSites = [] }: Props = $props();

	const tunnels = new Tunnels();

	onMount(() => {
		void tunnels.load();
		return tunnels.watch();
	});

	interface Way {
		tunnel: Tunnel | null;
		gone: boolean;
	}

	function wayOf(key: string): Way {
		return {
			tunnel: tunnels.tunnelFor(key),
			gone: key in tunnels.siteRoutes ? tunnels.isOrphaned(key) : tunnels.defaultIsOrphaned
		};
	}

	interface InUse {
		tunnel: Tunnel;
		sites: string;
	}

	const inUse = $derived.by((): InUse[] => {
		const own = tunnels.sites.filter((site) => site.key in tunnels.siteRoutes);
		return tunnels.items.flatMap((tunnel) => {
			const named = own
				.filter((site) => tunnels.siteRoutes[site.key] === tunnel.id)
				.map((site) => site.name)
				.sort((one, other) => one.localeCompare(other));
			const isDefault = tunnels.defaultRoute === tunnel.id;
			if (isDefault) {
				return [{ tunnel, sites: own.length > 0 ? 'Every other Site' : 'Every Site' }];
			}
			return named.length > 0 ? [{ tunnel, sites: named.join(', ') }] : [];
		});
	});

	const stranded = $derived.by((): string | null => {
		const own = tunnels.sites.filter((site) => site.key in tunnels.siteRoutes);
		const named = own
			.filter((site) => tunnels.isOrphaned(site.key))
			.map((site) => site.name)
			.sort((one, other) => one.localeCompare(other));
		if (tunnels.defaultIsOrphaned) named.push(own.length > 0 ? 'Every other Site' : 'Every Site');
		return named.length > 0 ? named.join(', ') : null;
	});
</script>

{#snippet through(tunnel: Tunnel)}
	{@const address = addressOf(tunnel)}
	<span class="tunnel">
		{tunnel.name}
		{#if address}
			<span class="server">
				Tunnel server
				<ExitAddress {address} what={addressPhrase(tunnel.name)} />
			</span>
		{/if}
		{#if tunnel.up}
			<Badge state="done" label="Connected" />
		{:else}
			<Badge state="blocked" label="Not connected" />
		{/if}
	</span>
{/snippet}

<div class="way">
	<span class="named">Connection</span>
	{#if session.secretsLocked}
		<p class="said">
			Your tunnels are locked. Enter your password in Settings &gt; Sites and Tunnels to download
			from Sites that use one.
		</p>
	{:else}
		<ul class="lines">
			{#if pastedSites.length > 0}
				{#each pastedSites as site (site.key)}
					{@const way = wayOf(site.key)}
					<li>
						<span class="site">{site.name}</span>
						{#if way.gone}
							<Badge state="failed" label="Tunnel deleted" />
						{:else if way.tunnel === null}
							<span class="said">uses your own IP address</span>
						{:else}
							<span class="said">uses</span>
							{@render through(way.tunnel)}
						{/if}
					</li>
				{/each}
			{:else}
				{#each inUse as one (one.tunnel.id)}
					<li>
						{@render through(one.tunnel)}
						<span class="said">for {one.sites}</span>
					</li>
				{:else}
					{#if stranded === null}
						<li><span class="said">Every Site uses your own IP address.</span></li>
					{/if}
				{/each}
				{#if stranded !== null}
					<li>
						<Badge state="failed" label="Tunnel deleted" />
						<span class="said">for {stranded}</span>
					</li>
				{/if}
			{/if}
		</ul>
	{/if}
	<Button tone="link" onclick={() => openSettings('sites', 'sites.routing')}>Edit</Button>
</div>

<style>
	.named {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.said {
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.way {
		display: flex;
		align-items: baseline;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin-block-start: var(--space-3);
		font: var(--text-body-sm);
	}

	.lines {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.lines li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	.site {
		color: var(--sift-ink);
	}

	.tunnel {
		display: inline-flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		color: var(--sift-ink-2);
	}

	.server {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		white-space: nowrap;
	}
</style>
