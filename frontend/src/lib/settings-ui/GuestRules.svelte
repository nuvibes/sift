<script lang="ts">
	/* Settings > User Management > What guests can do: the install's rules for every guest, beside
	 * the guests they apply to. An admin's section, as every row here is an admin's setting. */
	import { onMount } from 'svelte';
	import { showSettingsSection } from '$lib/settings-ui/settings-view';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { GUEST_RULES } from './Users.search';

	/* Whether a guest may change their own sign-in, for a guest several people share. */
	const GUESTS_CHANGE_KEY = 'guests.can_change_sign_in';
	/* Whether a guest may save a copy of what is shared with them. */
	const GUESTS_MAY_SAVE_KEY = 'guests.can_save_to_device';

	const declarations = new SettingsPanel();

	/* It reads again by itself when a rule changes in another window or by another admin. */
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
	<!-- A door to App History, drawn as every door on a pane is: the bordered press. -->
	<ActionRow
		id="users.saved"
		label={GUEST_RULES.saved.label}
		help={GUEST_RULES.saved.help}
		action={GUEST_RULES.saved.open}
		actionLabel={GUEST_RULES.saved.link}
		onclick={() => showSettingsSection('tasks', 'activity.saved')}
	/>
</SettingGroup>
