<script lang="ts">
	/* LIVE: nothing moves it (read as the pane opens and after each Sign out; no bell rings for a sign-in) */
	import { onMount } from 'svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { api } from '$lib/api/client';
	import type { SignedIn as Said } from '$lib/api/door';
	import { sayAgo } from '$lib/shell/when';
	import { toasts } from '$lib/shell/toasts.svelte';
	import ActionRow from './ActionRow.svelte';
	import FactRow from './FactRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { DEVICES } from './Profile.search';

	type SignedIn = Said & { name?: string | null };

	let devices = $state<SignedIn[]>([]);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);
	let ending = $state<string | null>(null);
	const ordered = $derived(
		[...devices].sort((a, b) => Number(b.current) - Number(a.current) || b.last_seen - a.last_seen)
	);

	const steps = new FirstFew(() => ordered.length);

	onMount(() => void load());

	async function load() {
		try {
			const answer = await api.get<SignedIn[]>('/auth/sessions');
			devices = Array.isArray(answer) ? answer : [];
			loadFailed = false;
		} catch (error) {
			[loadFailed, failure] = [true, error];
		}
	}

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
		} catch (error) {
			toasts.show("Sift couldn't sign out that device", { tone: 'error', failure: error });
		} finally {
			ending = null;
			await load();
		}
	}
</script>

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
		<Problem {failure} message="Sift couldn't load these devices. Reload the page to try again." />
	{:else}
		{#each steps.of(ordered) as device (device.id)}
			{@render row(device)}
		{/each}
		<ShowMore of={steps} noun={DEVICES.noun} />
	{/if}
</SettingGroup>
