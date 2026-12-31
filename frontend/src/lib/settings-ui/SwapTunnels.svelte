<script lang="ts">
	/* Settings > Swaps > Tunnels: the default tunnel for a swap (`swap.default_tunnel`), offered
	 * first when one is started or joined and used when a request is approved from a message.
	 * Whether each tunnel can start a swap is said beside its name here, as on Sites and Tunnels. */
	import { onMount } from 'svelte';
	import { MoreAbout, Select, SettingLink } from '$lib/components/common';
	import { canHostWords, DEFAULT_TUNNEL_KEY } from '$lib/components/swap/swap';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { fetchSettings, saveSettings } from '$lib/settings-ui/settings';
	import FieldRow from './FieldRow.svelte';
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

	/* The tunnel id stored as the default: "" is none chosen, and undefined is a server that does
	   not declare the setting at all, which reads the same way to a person. */
	let stored = $state<string | undefined>(undefined);
	let unsaved = $state<string | undefined>(undefined);

	async function read(): Promise<void> {
		try {
			for (const section of await fetchSettings()) {
				const entry = section.settings?.find((one) => one.key === DEFAULT_TUNNEL_KEY);
				if (entry) stored = typeof entry.value === 'string' ? entry.value : '';
			}
		} catch {
			// The box shows no choice, which is what an unread choice is to anybody here.
		}
	}

	onMount(() => {
		if (!tunnels) void own.load();
		void read();
	});
	whenChanged(settingChanges, () => void read());

	const options = $derived(
		list.items.map((one) => ({
			value: one.id,
			label: one.name,
			detail: canHostWords(one.can_host)
		}))
	);
	const chosen = $derived(list.items.find((one) => one.id === stored) ?? null);

	/** What stands under the box: the default is gone, unread, or cannot start a swap. */
	const says = $derived.by(() => {
		if (!stored) return null;
		if (!chosen) return list.problem === null ? COPY.usual.gone : COPY.usual.unread;
		return chosen.can_host === false ? COPY.usual.cannotHost(chosen.name) : null;
	});

	async function choose(next: string): Promise<void> {
		const before = stored;
		stored = next;
		unsaved = undefined;
		try {
			await saveSettings({ [DEFAULT_TUNNEL_KEY]: next });
		} catch {
			stored = before;
			unsaved = COPY.usual.cannotSave;
		}
	}
</script>

<SettingGroup id="swaps.tunnels" heading={COPY.heading} help={COPY.help}>
	<FieldRow id="swaps.default_tunnel" label={COPY.usual.name} error={unsaved}>
		{#snippet control({ id, describedBy, invalid })}
			<Select
				{id}
				value={chosen ? chosen.id : ''}
				onValueChange={(next) => void choose(next)}
				{options}
				label={COPY.usual.name}
				placeholder={COPY.usual.placeholder}
				{invalid}
				{describedBy}
			/>
		{/snippet}
		{#snippet under()}
			{#if says}<p class="says" role="status">{says}</p>{/if}
		{/snippet}
	</FieldRow>
	<MoreAbout about={COPY.about}>
		<p>
			{COPY.more}
			{COPY.hosting}
			<SettingLink section="sites" setting="sites.tunnels">{COPY.link}</SettingLink>.
		</p>
	</MoreAbout>
</SettingGroup>

<style>
	.says {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
