<script lang="ts">
	import { onMount } from 'svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import { canHostWords, DEFAULT_TUNNEL_KEY } from '$lib/components/swap/swap';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { fetchSettings, saveSettings } from '$lib/settings-ui/settings';
	import FieldRow from './FieldRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY as PANE } from './Swaps.search';
	import { Tunnels } from './tunnels-state.svelte';

	const COPY = PANE.tunnels;

	interface Props {
		tunnels?: Tunnels;
	}

	let { tunnels }: Props = $props();
	const own = new Tunnels();
	const list = $derived(tunnels ?? own);

	let stored = $state<string | undefined>(undefined);
	let unsaved = $state<string | undefined>(undefined);

	async function read(): Promise<void> {
		try {
			for (const section of await fetchSettings()) {
				const entry = section.settings?.find((one) => one.key === DEFAULT_TUNNEL_KEY);
				if (entry) stored = typeof entry.value === 'string' ? entry.value : '';
			}
		} catch {}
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
