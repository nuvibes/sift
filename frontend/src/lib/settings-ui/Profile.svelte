<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import FormCard from '$lib/components/common/FormCard.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import PasswordInput from '$lib/components/common/PasswordInput.svelte';
	import PasswordStrength from '$lib/components/common/PasswordStrength.svelte';
	import PinBox from '$lib/components/common/PinBox.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { PIN_DIGITS } from '$lib/components/common/PinBox.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { vault } from '$lib/shell/vault.svelte';
	import { signOut } from '$lib/shell/sign-out';
	import ActionRow from './ActionRow.svelte';
	import FactRow from './FactRow.svelte';
	import FieldRow from './FieldRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { LOOKED_AFTER, PASSWORD, PIN, PROFILE, SIGN_OUT, USERNAME, WHO } from './Profile.search';
	import PaneLede from './PaneLede.svelte';
	import { mayChangeSignIn } from '$lib/api/door';
	import SignInCodes from './SignInCodes.svelte';
	import SignedInDevices from './SignedInDevices.svelte';
	import { GREYED } from '$lib/tips/greyed';

	let oldPassword = $state('');
	let newPassword = $state('');
	let confirmation = $state('');
	let busy = $state(false);
	let oldError = $state<string | undefined>(undefined);
	let newError = $state<string | undefined>(undefined);

	const role = $derived(session.viewer?.role === 'admin' ? WHO.admin : WHO.guest);

	let newName = $state('');
	let nameError = $state<string | undefined>(undefined);
	let renaming = $state(false);

	$effect(() => {
		if (session.viewer && !newName) newName = session.viewer.username;
	});

	const nameChanged = $derived(
		newName.trim() !== '' && newName.trim() !== (session.viewer?.username ?? '')
	);
	const passwordReady = $derived(oldPassword !== '' && newPassword !== '' && confirmation !== '');

	let pinPassword = $state('');
	let newPin = $state('');
	let pinError = $state<string | null>(null);
	let savingPin = $state(false);

	onMount(() => void vault.load());
	const noPin = $derived(vault.loaded && !vault.pinSet);

	async function savePin(event: SubmitEvent) {
		event.preventDefault();
		if (savingPin || newPin.length !== PIN_DIGITS) return;
		savingPin = true;
		pinError = null;
		try {
			const refused = await vault.setPin(newPin, pinPassword);
			if (refused === 'wrong-password') pinError = "That password isn't correct.";
			else if (refused === 'not-a-pin') pinError = 'A PIN needs 6 digits.';
			else {
				pinPassword = '';
				newPin = '';
				toasts.show('PIN saved', { tone: 'success' });
			}
		} catch (error) {
			pinError = faultOr(error, "Sift couldn't save the PIN.");
		} finally {
			savingPin = false;
		}
	}

	async function renameSelf(event: SubmitEvent) {
		event.preventDefault();
		const viewer = session.viewer;
		if (renaming || !viewer) return;
		nameError = undefined;
		renaming = true;
		try {
			await api.post(`/auth/users/${viewer.id}/username`, { body: { username: newName } });
			await session.load();
			toasts.show('Username changed', { tone: 'success' });
		} catch (error) {
			if (error instanceof ApiError && (error.status === 409 || error.status === 429))
				nameError = error.detail ?? "That username can't be used.";
			else nameError = faultOr(error, "Sift couldn't save the username.");
		} finally {
			renaming = false;
		}
	}

	async function changePassword(event: SubmitEvent) {
		event.preventDefault();
		oldError = undefined;
		newError = undefined;

		if (newPassword !== confirmation) {
			newError = "The two new passwords don't match.";
			return;
		}

		busy = true;
		try {
			await api.post('/auth/password', {
				body: { old_password: oldPassword, new_password: newPassword }
			});
			oldPassword = '';
			newPassword = '';
			confirmation = '';
			toasts.show('Password changed. Other devices have been signed out.', { tone: 'success' });
		} catch (error) {
			if (error instanceof ApiError && error.status === 401) {
				oldError = "That isn't your current password.";
			} else if (error instanceof ApiError && error.status === 422) {
				newError = error.detail ?? "That password doesn't meet the requirements.";
			} else {
				toasts.show(saveProblem(error, "Sift couldn't change the password"), {
					tone: 'error',
					failure: error
				});
			}
		} finally {
			busy = false;
		}
	}
</script>

<PaneLede text={mayChangeSignIn(session.viewer) ? PROFILE.lede : PROFILE.ledeLookedAfter} />

{#if session.viewer}
	<SettingGroup id="profile.who">
		<FactRow label={WHO.label} help={role} fact={session.viewer.username} />
	</SettingGroup>
{/if}

{#if !mayChangeSignIn(session.viewer)}
	<SettingGroup id="profile.looked-after">
		<Note>{LOOKED_AFTER}</Note>
	</SettingGroup>
{:else}
	<SettingGroup id="profile.name" heading={USERNAME.name} help={USERNAME.lede}>
		<FormCard onsubmit={renameSelf}>
			<FieldRow label="Username" error={nameError}>
				{#snippet control({ id, describedBy, invalid })}
					<TextInput
						{id}
						{describedBy}
						{invalid}
						type="text"
						autocomplete="username"
						autocapitalize="none"
						spellcheck="false"
						bind:value={newName}
					/>
				{/snippet}
				{#snippet press()}
					<Hint
						onlyWhy
						heading="Rename"
						sentence={newName.trim() === ''
							? GREYED.noUsername
							: nameChanged
								? ''
								: GREYED.sameUsername}
					>
						<Button type="submit" icon="edit_square" busy={renaming} disabled={!nameChanged}>
							Rename
						</Button>
					</Hint>
				{/snippet}
			</FieldRow>
		</FormCard>
	</SettingGroup>

	<SettingGroup
		id="profile.password"
		heading={PASSWORD.name}
		help={session.isAdmin ? PASSWORD.ledeAdmin : PASSWORD.ledeGuest}
	>
		<FormCard onsubmit={changePassword}>
			<FieldRow label="Current password" error={oldError}>
				{#snippet control({ id, describedBy, invalid })}
					<PasswordInput
						{id}
						{describedBy}
						{invalid}
						autocomplete="current-password"
						bind:value={oldPassword}
					/>
				{/snippet}
			</FieldRow>

			<FieldRow label="New password" error={newError}>
				{#snippet control({ id, describedBy, invalid })}
					<PasswordInput {id} {describedBy} {invalid} bind:value={newPassword} />
				{/snippet}
				{#snippet under()}
					<PasswordStrength password={newPassword} />
				{/snippet}
			</FieldRow>

			<FieldRow label="New password again">
				{#snippet control({ id, describedBy })}
					<PasswordInput {id} {describedBy} bind:value={confirmation} />
				{/snippet}
				{#snippet press()}
					<Hint onlyWhy heading="Save password" sentence={passwordReady ? '' : GREYED.emptyBoxes}>
						<Button type="submit" tone="primary" icon="save" {busy} disabled={!passwordReady}>
							Save password
						</Button>
					</Hint>
				{/snippet}
			</FieldRow>
		</FormCard>
	</SettingGroup>
{/if}

<SettingGroup
	id="profile.pin"
	heading={PIN.name}
	help={noPin ? PIN.ledeUnset : vault.loaded ? PIN.ledeSet : undefined}
>
	<FormCard onsubmit={savePin}>
		<FieldRow
			label="Your password"
			help="Enter your password, so nobody else can change your PIN if you leave Sift open."
		>
			{#snippet control({ id, describedBy })}
				<TextInput
					{id}
					{describedBy}
					type="password"
					autocomplete="current-password"
					bind:value={pinPassword}
				/>
			{/snippet}
		</FieldRow>

		<FieldRow label="New PIN" help="Six digits." error={pinError ?? undefined}>
			{#snippet control({ id, describedBy, invalid })}
				<PinBox {id} {describedBy} {invalid} bind:value={newPin} />
			{/snippet}
			{#snippet press()}
				<Hint
					onlyWhy
					heading={noPin ? 'Create PIN' : 'Save PIN'}
					sentence={pinPassword === ''
						? GREYED.noPassword
						: newPin.length === PIN_DIGITS
							? ''
							: GREYED.shortPin}
				>
					<Button
						type="submit"
						tone="primary"
						icon={noPin ? 'add' : 'save'}
						disabled={savingPin || !pinPassword || newPin.length !== PIN_DIGITS}
					>
						{savingPin ? 'Saving\u2026' : noPin ? 'Create PIN' : 'Save PIN'}
					</Button>
				</Hint>
			{/snippet}
		</FieldRow>
	</FormCard>

	<p class="note">{PIN.after}</p>
</SettingGroup>

{#if mayChangeSignIn(session.viewer)}
	<SignInCodes />

	<SignedInDevices />
{/if}

<SettingGroup heading={SIGN_OUT.name}>
	<ActionRow
		id="profile.sign-out"
		label={SIGN_OUT.row}
		help={session.isAdmin ? SIGN_OUT.help : SIGN_OUT.helpGuest}
		action={SIGN_OUT.action}
		onclick={() => void signOut()}
	/>
</SettingGroup>

<style>
	.note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
