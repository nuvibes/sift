<script lang="ts">
	import { onMount } from 'svelte';
	import { showSettingsSection } from '$lib/settings-ui/settings-view';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { GUEST_RULES } from './Users.search';

	const GUESTS_CHANGE_KEY = 'guests.can_change_sign_in';
	const GUESTS_MAY_SAVE_KEY = 'guests.can_save_to_device';

	const declarations = new SettingsPanel();

	onMount(() => void declarations.load());
</script>

<SettingGroup id="users.guest_rules" heading={GUEST_RULES.heading} help={GUEST_RULES.help}>
	{#each [GUESTS_CHANGE_KEY, GUESTS_MAY_SAVE_KEY] as key (key)}
		{@const entry = declarations.entry(key)}
		{#if entry}
			<SettingRow
				{entry}
				value={declarations.value(key)}
				onchange={(next: unknown) => void declarations.save(key, next)}
			/>
		{/if}
	{/each}
	<ActionRow
		id="users.saved"
		label={GUEST_RULES.saved.label}
		help={GUEST_RULES.saved.help}
		action={GUEST_RULES.saved.open}
		actionLabel={GUEST_RULES.saved.link}
		onclick={() => showSettingsSection('tasks', 'activity.saved')}
	/>
</SettingGroup>
