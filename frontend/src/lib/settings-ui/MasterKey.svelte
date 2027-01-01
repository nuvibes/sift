<script lang="ts">
	/* LIVE: nothing moves it (only this form changes the key) */
	import Button from '$lib/components/common/Button.svelte';
	import FormCard from '$lib/components/common/FormCard.svelte';
	import PasswordInput from '$lib/components/common/PasswordInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { toasts } from '$lib/shell/toasts.svelte';
	import FieldRow from './FieldRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { KEY } from './Privacy.search';
	import { GREYED } from '$lib/tips/greyed';

	let password = $state('');
	let working = $state(false);
	let problem = $state<string | undefined>(undefined);

	async function change(event: SubmitEvent) {
		event.preventDefault();
		if (working || !password) return;
		working = true;
		problem = undefined;
		try {
			await api.post('/auth/master-key', { body: { password } });
			password = '';
			toasts.show(KEY.done, { tone: 'success' });
		} catch (error) {
			if (error instanceof ApiError && error.status === 401) problem = KEY.wrong;
			else problem = (error instanceof ApiError && error.detail) || KEY.failed;
		} finally {
			working = false;
		}
	}
</script>

<SettingGroup id="privacy.saved_key" heading={KEY.name} help={KEY.help}>
	<FormCard onsubmit={change}>
		<FieldRow label={KEY.password} error={problem}>
			{#snippet control({ id, describedBy, invalid })}
				<PasswordInput
					{id}
					{describedBy}
					{invalid}
					autocomplete="current-password"
					bind:value={password}
				/>
			{/snippet}
			{#snippet press()}
				<Hint onlyWhy heading={KEY.action} sentence={password ? '' : GREYED.noPassword}>
					<Button type="submit" tone="ghost" busy={working} disabled={!password}>
						{KEY.action}
					</Button>
				</Hint>
			{/snippet}
		</FieldRow>
	</FormCard>
</SettingGroup>
