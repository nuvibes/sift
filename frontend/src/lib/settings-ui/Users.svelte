<script lang="ts">
	/* DRESSED BY: .item, .ui-menu (the shared ContextMenu and ContextMenuItem style the rows and the */

	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { assess } from '$lib/shell/password-strength';
	import { copyText } from '$lib/shell/clipboard';
	import { sayWhen } from '$lib/shell/when';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import FormCard from '$lib/components/common/FormCard.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import PasswordInput from '$lib/components/common/PasswordInput.svelte';
	import PasswordStrength from '$lib/components/common/PasswordStrength.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import ActionRow from './ActionRow.svelte';
	import AddToGroup from './AddToGroup.svelte';
	import FieldRow from './FieldRow.svelte';
	import FactRow from './FactRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import GuestGroups from './GuestGroups.svelte';
	import GuestRules from './GuestRules.svelte';
	import UserGrants from './UserGrants.svelte';
	import { drilldown } from './drilldown.svelte';
	import { GRANTS_PAGE, GROUPS, GUESTS, RANDOM_GUEST } from './Users.search';
	import { ONE_GUEST_EACH } from '$lib/library/sharing-marks';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { components } from '$lib/api/schema';
	import type { Invite } from '$lib/api/door';
	import { fetchSettingValues } from './settings';
	import { inviteLink, PUBLIC_ADDRESS_KEY, type InviteLink } from './invite-link';
	import { GREYED, momentary } from '$lib/tips/greyed';

	type User = components['schemas']['UserResponse'] & { invite_ends_at?: number | null };

	let signingOut = $state<User | null>(null);
	let signOutOpen = $state(false);

	let invited = $state<{ user: User; link: InviteLink } | null>(null);

	async function signOutEverywhere(user: User) {
		busy = user.id;
		try {
			await api.post<void>(`/auth/users/${encodeURIComponent(user.id)}/sign-out`);
			await load();
			toasts.show(`${user.username} was signed out everywhere`, { tone: 'success' });
		} catch (error) {
			toasts.show(`Sift couldn't sign ${user.username} out`, { tone: 'error', failure: error });
		} finally {
			busy = null;
		}
	}

	async function invite(user: User) {
		busy = user.id;
		try {
			const made = await api.post<Invite>(`/auth/users/${encodeURIComponent(user.id)}/invite`);
			const values = await fetchSettingValues().catch(() => new Map<string, unknown>());
			invited = {
				user,
				link: inviteLink(made.token, values.get(PUBLIC_ADDRESS_KEY), window.location.origin)
			};
			await load();
		} catch (error) {
			toasts.show(`Sift couldn't create a link for ${user.username}`, {
				tone: 'error',
				failure: error
			});
		} finally {
			busy = null;
		}
	}

	async function copyLink() {
		if (!invited) return;
		const copied = await copyText(invited.link.link);
		toasts.show(
			copied ? 'Link copied' : "Sift couldn't copy the link. Select it and copy it yourself.",
			{
				tone: copied ? 'success' : 'error'
			}
		);
	}

	function inviteWords(user: User): string {
		const ends = user.invite_ends_at;
		if (ends === null || ends === undefined) return '';
		return `. An unused invite link stops working ${sayWhen(ends, Date.now() / 1000)}`;
	}

	async function cancelInvite(user: User) {
		busy = user.id;
		try {
			await api.del<void>(`/auth/users/${encodeURIComponent(user.id)}/invite`);
			if (invited?.user.id === user.id) invited = null;
			await load();
			toasts.show(`The invite link for ${user.username} was canceled`, { tone: 'success' });
		} catch (error) {
			toasts.show(`Sift couldn't cancel the link for ${user.username}`, {
				tone: 'error',
				failure: error
			});
		} finally {
			busy = null;
		}
	}

	function signedInWords(user: User): string {
		const count = user.signed_in;
		if (count === 0) return 'Not signed in anywhere';
		return count === 1 ? 'Signed in on 1 device' : `Signed in on ${count} devices`;
	}

	let users = $state<User[]>([]);
	let loadFailed = $state(false);
	let failure = $state<unknown>(null);

	let newUsername = $state('');
	let newPassword = $state('');
	let newPasswordAgain = $state('');
	let creating = $state(false);
	let nameError = $state<string | undefined>(undefined);
	let passwordError = $state<string | undefined>(undefined);

	let busy = $state<string | null>(null);

	let reset = $state<{ user: User; password: string; again: string; error?: string } | null>(null);

	let removing = $state<User | null>(null);
	let removeOpen = $state(false);

	let generated = $state<{ user: User; password: string } | null>(null);
	let generating = $state(false);

	let renaming = $state<User | null>(null);
	let newName = $state('');
	let renameError = $state<string | undefined>(undefined);

	let groupSheet = $state<ReturnType<typeof AddToGroup> | null>(null);

	let grantsOf = $state<User | null>(null);

	function showGrants(user: User) {
		grantsOf = user;
		drilldown.open(GRANTS_PAGE.title(user.username), grantsPage, GRANTS_PAGE.verb);
	}

	async function generate() {
		if (generating) return;
		generating = true;
		try {
			generated =
				await api.post<components['schemas']['GeneratedUserResponse']>('/auth/users/generate');
			await load();
		} catch (error) {
			toasts.show("Sift couldn't create a guest", { tone: 'error', failure: error });
		} finally {
			generating = false;
		}
	}

	async function copyPassword() {
		if (!generated) return;
		const copied = await copyText(generated.password);
		toasts.show(
			copied ? 'Password copied' : "Sift couldn't copy the password. Write it down instead.",
			{
				tone: copied ? 'success' : 'error'
			}
		);
	}

	async function rename(event: SubmitEvent) {
		event.preventDefault();
		const user = renaming;
		if (!user) return;
		renameError = undefined;
		busy = user.id;
		try {
			await api.post<User>(`/auth/users/${user.id}/username`, {
				body: { username: newName }
			});
			renaming = null;
			await load();
			if (user.id === session.viewer?.id) await session.load();
			toasts.show('Guest renamed', { tone: 'success' });
		} catch (error) {
			if (error instanceof ApiError && error.status === 409)
				renameError = error.detail ?? "That username can't be used.";
			else renameError = faultOr(error, "Sift couldn't save the username.");
		} finally {
			busy = null;
		}
	}

	const guests = $derived(users.filter((user) => user.role === 'guest'));

	function userVerbs(user: User): Verb[] {
		return [
			{
				id: 'grants',
				label: GRANTS_PAGE.verb,
				icon: 'visibility',
				run: () => showGrants(user)
			},
			{
				id: 'group',
				label: GROUPS.addTo,
				icon: 'group',
				run: () => void groupSheet?.choose(user)
			},
			{
				id: 'signin',
				label: user.disabled ? 'Turn on sign-in' : 'Turn off sign-in',
				icon: user.disabled ? 'check' : 'block',
				run: () => void setDisabled(user, !user.disabled)
			},
			{
				id: 'rename',
				label: 'Rename',
				icon: 'edit_square',
				run: () => {
					renaming = user;
					newName = user.username;
					renameError = undefined;
				}
			},
			{
				id: 'reset',
				label: 'Reset password',
				icon: 'lock',
				run: () => {
					reset = { user, password: '', again: '' };
				}
			},
			{
				id: 'invite',
				label: 'Create invite link',
				icon: 'link',
				run: () => void invite(user)
			},
			{
				id: 'signout',
				label: 'Sign out everywhere',
				icon: 'link_off',
				run: () => {
					signingOut = user;
					signOutOpen = true;
				}
			},
			{
				id: 'remove',
				label: 'Delete',
				icon: 'delete',
				filled: true,
				destructive: true,
				run: () => {
					removing = user;
					removeOpen = true;
				}
			}
		];
	}

	onMount(() => {
		void load();
	});
	whenChanged(settingChanges, () => void load());

	async function load() {
		try {
			users = await api.get<User[]>('/auth/users');
			loadFailed = false;
		} catch (error) {
			[loadFailed, failure] = [true, error];
		}
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		if (creating) return;
		nameError = undefined;
		passwordError = undefined;
		if (newPassword !== newPasswordAgain) {
			passwordError = "The two passwords don't match.";
			return;
		}
		creating = true;
		try {
			await api.post<User>('/auth/users', {
				body: { username: newUsername, password: newPassword }
			});
			newUsername = '';
			newPassword = '';
			newPasswordAgain = '';
			await load();
			toasts.show('Guest created', { tone: 'success' });
		} catch (error) {
			if (error instanceof ApiError && error.status === 409)
				nameError = error.detail ?? "That username can't be used.";
			else if (error instanceof ApiError && error.status === 422)
				passwordError = error.detail ?? "That password doesn't meet the requirements.";
			else toasts.show("Sift couldn't create the guest", { tone: 'error', failure: error });
		} finally {
			creating = false;
		}
	}

	async function setDisabled(user: User, disabled: boolean) {
		busy = user.id;
		try {
			await api.put<User>(`/auth/users/${user.id}/disabled`, { body: { disabled } });
			await load();
		} catch (error) {
			toasts.show("Sift couldn't change that guest's sign-in", { tone: 'error', failure: error });
		} finally {
			busy = null;
		}
	}

	async function resetTheirPassword(event: SubmitEvent) {
		event.preventDefault();
		const form = reset;
		if (!form) return;
		const { user } = form;
		form.error = undefined;
		if (form.password !== form.again) {
			form.error = "The two passwords don't match.";
			return;
		}
		busy = user.id;
		try {
			await api.post<void>(`/auth/users/${user.id}/password`, {
				body: { new_password: form.password }
			});
			if (reset === form) reset = null;
			toasts.show(`${user.username} has been signed out and needs the new password`, {
				tone: 'success'
			});
		} catch (error) {
			if (error instanceof ApiError && error.status === 422)
				form.error = error.detail ?? "That password doesn't meet the requirements.";
			else form.error = faultOr(error, "Sift couldn't save the new password.");
		} finally {
			busy = null;
		}
	}

	async function remove(user: User) {
		busy = user.id;
		try {
			await api.del<void>(`/auth/users/${user.id}`);
			await load();
			toasts.show(`${user.username} was deleted`, { tone: 'success' });
		} catch (error) {
			toasts.show(`Sift couldn't delete ${user.username}`, { tone: 'error', failure: error });
		} finally {
			busy = null;
		}
	}
</script>

<section>
	<header>
		<p class="lede">
			Add guests to your library. They can't see anything until you share it with them.
		</p>
	</header>

	{#if loadFailed}
		<Problem {failure} message="Sift couldn't load these users. Reload the page to try again." />
	{:else}
		<SettingGroup
			heading="New guest"
			help="Choose the guest's password yourself, or send them an invite link so they can choose their own."
		>
			<MoreAbout
				text="Sift doesn't send emails, so give the guest their password yourself. They can only change it if you turn on Guests can change their own sign-in."
			/>
			<Note>{ONE_GUEST_EACH}</Note>
			<FormCard onsubmit={create}>
				<FieldRow label="Username" error={nameError}>
					{#snippet control({ id, describedBy, invalid })}
						<TextInput
							{id}
							{describedBy}
							{invalid}
							type="text"
							autocomplete="off"
							bind:value={newUsername}
						/>
					{/snippet}
				</FieldRow>

				<FieldRow label="First password" error={passwordError}>
					{#snippet control({ id, describedBy, invalid })}
						<PasswordInput {id} {describedBy} {invalid} bind:value={newPassword} />
					{/snippet}
					{#snippet under()}
						<PasswordStrength password={newPassword} />
					{/snippet}
				</FieldRow>

				<FieldRow label="First password again">
					{#snippet control({ id, describedBy })}
						<PasswordInput {id} {describedBy} bind:value={newPasswordAgain} />
					{/snippet}
					{#snippet press()}
						<Hint
							onlyWhy
							heading="Create guest"
							sentence={!newUsername
								? GREYED.noUsername
								: !assess(newPassword).acceptable
									? GREYED.weakPassword
									: newPasswordAgain
										? ''
										: GREYED.emptyBoxes}
						>
							<Button
								type="submit"
								icon="add"
								disabled={creating ||
									!newUsername ||
									!assess(newPassword).acceptable ||
									!newPasswordAgain}
							>
								{creating ? 'Creating\u2026' : 'Create guest'}
							</Button>
						</Hint>
					{/snippet}
				</FieldRow>
			</FormCard>

			<ActionRow
				id="users.invent"
				label={RANDOM_GUEST.name}
				help={RANDOM_GUEST.help}
				action={generating ? 'Creating\u2026' : 'Create'}
				busy={generating}
				onclick={() => void generate()}
			/>

			{#if generated}
				<Panel inset="lg" corner="md" floating>
					<div class="generated">
						<p class="username">{generated.user.username}</p>
						<p class="password">{generated.password}</p>
						<p class="note">
							Sift only shows this password once. If you lose it, set a new one from the guest's row
							below.
						</p>
						<span class="actions">
							<Button tone="ghost" icon="content_copy" onclick={() => void copyPassword()}>
								Copy password
							</Button>
							<Button tone="ghost" onclick={() => (generated = null)}>Done</Button>
						</span>
					</div>
				</Panel>
			{/if}
		</SettingGroup>

		<SettingGroup id="users.guests" heading={GUESTS.name}>
			<div id="users.grants">
				{#if guests.length === 0}
					<p class="note">No guests yet.</p>
				{:else}
					<DataRows items={guests} key={(user: User) => user.id} label="Guests" edges>
						{#snippet row(user: User)}
							<DataRow verbs={userVerbs(user)} ids={[user.id]} menuLabel="More for {user.username}">
								<span class="who" class:off={user.disabled}>
									<span class="name">{user.username}</span>
									<span class="state">
										{user.disabled ? 'Sign-in turned off' : 'Can sign in'}. {signedInWords(
											user
										)}{inviteWords(user)}
									</span>
								</span>
								{#snippet trailing()}
									{#if user.invite_ends_at}
										<Button
											tone="ghost"
											disabled={momentary(busy === user.id)}
											aria-label="Cancel the invite link for {user.username}"
											onclick={() => void cancelInvite(user)}
										>
											Cancel
										</Button>
									{/if}
								{/snippet}
							</DataRow>
						{/snippet}
					</DataRows>

					<p class="note">Turning off sign-in also signs the guest out everywhere immediately.</p>
				{/if}
			</div>

			{#if invited}
				<div class="apart">
					<Panel inset="lg" corner="md" floating>
						<div class="generated">
							<p class="username">Invite link for {invited.user.username}</p>
							<p class="password">{invited.link.link}</p>
							<p class="note">
								Copy the link now, because Sift only shows it once. It works once and expires after
								a week. Send it privately, because anyone with the link can set {invited.user
									.username}'s password.
							</p>
							<MoreAbout text="This cancels the guest's previous invite link." />
							{#if invited.link.homeOnly}
								<Note tone="caution">
									You haven't set a public address in Privacy and Security, so this link only works
									on your own network.
								</Note>
							{/if}
							<span class="actions">
								<Button tone="ghost" icon="content_copy" onclick={() => void copyLink()}>
									Copy link
								</Button>
								<Button tone="ghost" onclick={() => (invited = null)}>Done</Button>
							</span>
						</div>
					</Panel>
				</div>
			{/if}
		</SettingGroup>

		<GuestGroups {guests} />

		{#if renaming}
			<SettingGroup
				heading="Rename {renaming.username}"
				help="Change this guest's username. This doesn't sign them out or change what they can see."
			>
				<FormCard onsubmit={rename}>
					<FieldRow label="Username" error={renameError}>
						{#snippet control({ id, describedBy, invalid })}
							<TextInput
								{id}
								{describedBy}
								{invalid}
								type="text"
								autocomplete="off"
								bind:value={newName}
							/>
						{/snippet}
						{#snippet press()}
							<Button tone="ghost" onclick={() => (renaming = null)}>Cancel</Button>
							<Hint onlyWhy heading="Rename" sentence={newName ? '' : GREYED.noUsername}>
								<Button type="submit" icon="edit_square" disabled={!newName}>Rename</Button>
							</Hint>
						{/snippet}
					</FieldRow>
				</FormCard>
			</SettingGroup>
		{/if}

		{#if reset}
			{#key reset}
				{@const form = reset}
				<SettingGroup
					heading="New password for {form.user.username}"
					help="Set a new password for a guest who forgot theirs. This signs them out everywhere."
				>
					<FormCard onsubmit={resetTheirPassword}>
						<FieldRow label="New password" error={form.error}>
							{#snippet control({ id, describedBy, invalid })}
								<PasswordInput {id} {describedBy} {invalid} bind:value={form.password} />
							{/snippet}
							{#snippet under()}
								<PasswordStrength password={form.password} />
							{/snippet}
						</FieldRow>

						<FieldRow label="New password again">
							{#snippet control({ id, describedBy })}
								<PasswordInput {id} {describedBy} bind:value={form.again} />
							{/snippet}
							{#snippet press()}
								<Button tone="ghost" onclick={() => (reset = null)}>Cancel</Button>
								<Hint
									onlyWhy
									heading="Reset password"
									sentence={form.password && form.again ? '' : GREYED.emptyBoxes}
								>
									<Button type="submit" disabled={!form.password || !form.again}>
										Reset password
									</Button>
								</Hint>
							{/snippet}
						</FieldRow>
					</FormCard>
				</SettingGroup>
			{/key}
		{/if}

		<GuestRules />

		<SettingGroup heading="Your account">
			<FactRow
				label="Signed in as"
				help="To change your password, use Profile. If you forget it, you can reset it with a command on the computer running Sift."
				disclosure="There's no reset email."
				fact={session.viewer?.username ?? ''}
			/>
		</SettingGroup>
	{/if}
</section>

{#snippet grantsPage()}
	{#if grantsOf}{#key grantsOf.id}<UserGrants user={grantsOf.id} />{/key}{/if}
{/snippet}

<AddToGroup bind:this={groupSheet} />

<ConfirmDialog
	bind:open={signOutOpen}
	title={signingOut ? `Sign ${signingOut.username} out everywhere?` : 'Sign this guest out?'}
	consequence="This signs the guest out of every device. Their password still works, so reset it too if someone else knows it."
	confirmLabel="Sign out everywhere"
	onconfirm={() => {
		if (signingOut) void signOutEverywhere(signingOut);
	}}
/>

<ConfirmDialog
	bind:open={removeOpen}
	title={removing ? `Delete ${removing.username}?` : 'Delete this guest?'}
	consequence="This deletes the guest's account, Collections and Loops. It doesn't delete your files."
	confirmLabel="Delete guest"
	onconfirm={() => {
		if (removing) void remove(removing);
	}}
/>

<style>
	.generated {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.apart {
		margin-top: var(--space-3);
	}

	.username {
		margin: 0;
		font: var(--text-body);
		font-weight: 600;
		color: var(--sift-ink);
	}

	.password {
		margin: 0;
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
		letter-spacing: 0.04em;
		color: var(--sift-ink);
		user-select: all;
		word-break: break-all;
	}

	.lede,
	.note {
		margin: var(--space-2) 0 0;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.lede {
		margin-block-end: var(--space-6);
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.who.off .name {
		color: var(--sift-ink-3);
	}

	.who {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
		min-inline-size: 0;
	}

	.name {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.state {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.actions {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		flex: none;
	}
</style>
