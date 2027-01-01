<script lang="ts">
	import { onMount } from 'svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import CookiesSheet from '$lib/components/downloads/CookiesSheet.svelte';
	import { session } from '$lib/shell/session.svelte';
	import ActionRow from './ActionRow.svelte';
	import Routing from './Routing.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SupportedSitesSection from './SupportedSites.svelte';
	import { Connections, nameOf } from './connections-state.svelte';
	import TunnelsSection from './Tunnels.svelte';
	import { Tunnels } from './tunnels-state.svelte';
	import UnlockSecrets from './UnlockSecrets.svelte';
	import PaneLede from './PaneLede.svelte';
	import { COPY } from './Sites.search';
	import { GREYED } from '$lib/tips/greyed';

	const connections = new Connections();
	connections.follow();
	const tunnels = new Tunnels();

	let sheetOpen = $state(false);

	onMount(() => connections.load());

	const saved = $derived(connections.items);
	const summary = $derived.by(() => {
		if (saved.length === 0) return COPY.cookies.none;
		if (saved.length > 1) return COPY.cookies.saved(saved.length);
		return COPY.cookies.savedFor(nameOf(saved[0].site, connections.sites));
	});
</script>

<PaneLede text={COPY.lede} />

<UnlockSecrets onunlocked={() => void tunnels.load()} />

<SettingGroup id="sites.cookies" heading={COPY.cookies.name} help={COPY.cookies.lede}>
	<Problem message={connections.problem} />
	<ActionRow
		id="sites.cookies-saved"
		label={COPY.cookies.row}
		help={summary}
		action={COPY.cookies.edit}
		icon="edit"
		disabled={session.secretsLocked}
		why={session.secretsLocked ? GREYED.secretsLocked : ''}
		onclick={() => (sheetOpen = true)}
	/>
</SettingGroup>

<TunnelsSection {tunnels} />

<Routing />

<SupportedSitesSection />

<CookiesSheet bind:open={sheetOpen} site={null} onsaved={() => void connections.load()} />
