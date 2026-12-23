<script lang="ts">
	/* Settings > Swaps > Tunnels: the tunnel this Sift dials through when it JOINS a swap
	 * (`swap.guest_tunnel`). Which tunnels can host one is said on each tunnel's row on Sites and
	 * Tunnels. */
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { MoreAbout, SettingLink } from '$lib/components/common';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { fetchSettings } from '$lib/settings-ui/settings';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY as PANE } from './Swaps.search';
	import { Tunnels } from './tunnels-state.svelte';

	const COPY = PANE.tunnels;

	interface Props {
		/** The tunnel list, read here unless a caller already reads it. */
		tunnels?: Tunnels;
	}

	let { tunnels }: Props = $props();
	/* Read here when nobody hands a list: the Swaps pane has no other reader of it. */
	const own = new Tunnels();
	const list = $derived(tunnels ?? own);

	/** The setting that holds the join's tunnel, by the key the server declared it under. */
	const GUEST_TUNNEL_KEY = 'swap.guest_tunnel';

	/* The tunnel id stored for the join: "" is not chosen yet, and undefined is a server that
	   does not declare the setting at all, which reads the same way to a person. */
	let guest = $state<string | undefined>(undefined);

	async function readGuest(): Promise<void> {
		try {
			for (const section of await fetchSettings()) {
				const entry = section.settings?.find((one) => one.key === GUEST_TUNNEL_KEY);
				if (entry) guest = typeof entry.value === 'string' ? entry.value : '';
			}
		} catch {
			// The row says "not chosen yet", which is what an unread choice is to anybody here.
		}
	}

	onMount(() => {
		if (!tunnels) void own.load();
		void readGuest();
	});
	whenChanged(settingChanges, () => void readGuest());

	/** What the join row says: the tunnel by name, not chosen, or chosen and since deleted. */
	const joinSays = $derived.by(() => {
		if (!guest) return COPY.join.unchosen;
		const named = list.items.find((one) => one.id === guest);
		if (named) return COPY.join.chosen(named.name);
		// A list that couldn't be read says nothing about whether the tunnel is still there.
		return list.problem === null ? COPY.join.gone : COPY.join.unread;
	});
</script>

<SettingGroup id="swaps.tunnels" heading={COPY.heading} help={COPY.help}>
	<ActionRow
		id="swaps.join_tunnel"
		label={COPY.join.name}
		help={joinSays}
		action={COPY.join.open}
		actionLabel={COPY.join.openLabel}
		onclick={() => void goto('/swap')}
	/>
	<MoreAbout about={COPY.about}>
		<p>
			{COPY.more}
			{COPY.hosting}
			<SettingLink section="sites" setting="sites.tunnels">{COPY.link}</SettingLink>.
		</p>
	</MoreAbout>
</SettingGroup>
