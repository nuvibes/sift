<script lang="ts">
	/* Every device signed in as you, and a way to sign each one out but this. */
	/* LIVE: nothing moves it (read as the pane opens and after each Sign out; no bell rings for a sign-in) */
	import { onMount } from 'svelte';
	import { Fold, Problem } from '$lib/components/common';
	import { api } from '$lib/api/client';
	import type { SignedIn as Said } from '$lib/api/door';
	import { sayAgo } from '$lib/shell/when';
	import { toasts } from '$lib/shell/toasts.svelte';
	import ActionRow from './ActionRow.svelte';
	import FactRow from './FactRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { DEVICES } from './Profile.search';

	/* `name` as the server sends it, until the generated types carry it. */
	type SignedIn = Said & { name?: string | null };

	let devices = $state<SignedIn[]>([]);
	let loadFailed = $state(false);
	let ending = $state<string | null>(null);
	/* This device, then the five used last. */
	const SHOWN = 6;
	const ordered = $derived(
		[...devices].sort((a, b) => Number(b.current) - Number(a.current) || b.last_seen - a.last_seen)
	);

	onMount(() => void load());

	async function load() {
		try {
			const answer = await api.get<SignedIn[]>('/auth/sessions');
			devices = Array.isArray(answer) ? answer : [];
			loadFailed = false;
		} catch {
			loadFailed = true;
		}
	}

	/* What the browser said it is ("Chrome on Windows"), or else its kind of window. */
	function kindOf(device: SignedIn): string {
		return device.name ?? DEVICES.kinds[device.kind] ?? DEVICES.kinds.unknown;
	}

	function signOutLabel(device: SignedIn): string {
		return device.name
			? `Sign out ${device.name}`
			: `Sign out this ${kindOf(device).toLowerCase()}`;
	}

	function when(device: SignedIn): string {
		const now = Date.now() / 1000;
		const said = `Signed in ${sayAgo(device.since, now)}, last used ${sayAgo(device.last_seen, now)}.`;
		return device.outside ? `${said} ${DEVICES.outside}` : said;
	}

	async function end(device: SignedIn) {
		if (ending) return;
		ending = device.id;
		try {
			await api.del(`/auth/sessions/${encodeURIComponent(device.id)}`);
			toasts.show(`${kindOf(device)} signed out`, { tone: 'success' });
		} catch {
			toasts.show("That device couldn't be signed out", { tone: 'error' });
		} finally {
			ending = null;
			await load();
		}
	}
</script>

<!-- This device first, then the five used last; every other one is one press away. -->
{#snippet row(device: SignedIn)}
	{#if device.current}
		<FactRow label={kindOf(device)} help={when(device)} fact={DEVICES.here} />
	{:else}
		<ActionRow
			label={kindOf(device)}
			help={when(device)}
			action="Sign out"
			actionLabel={signOutLabel(device)}
			busy={ending === device.id}
			onclick={() => void end(device)}
		/>
	{/if}
{/snippet}

<SettingGroup id="profile.devices" heading={DEVICES.name} help={DEVICES.help}>
	{#if loadFailed}
		<Problem message="These devices couldn't be loaded. Reload the page to try again." />
	{:else}
		{#each ordered.slice(0, SHOWN) as device (device.id)}
			{@render row(device)}
		{/each}
		{#if ordered.length > SHOWN}
			<Fold summary={DEVICES.all(ordered.length)}>
				{#each ordered.slice(SHOWN) as device (device.id)}
					{@render row(device)}
				{/each}
			</Fold>
		{/if}
	{/if}
</SettingGroup>
