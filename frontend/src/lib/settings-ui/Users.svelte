<script lang="ts">
	/* DRESSED BY: .item, .ui-menu (the shared ContextMenu and ContextMenuItem style the rows and the
	   surface this file hands them, with `:global` from their own files). */

	/* The users who may sign in, and where they come from. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { api, ApiError } from '$lib/api/client';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { assess } from '$lib/shell/password-strength';
	import { copyText } from '$lib/shell/clipboard';
	import { sayWhen } from '$lib/shell/when';
	import {
		Button,
		ConfirmDialog,
		FormCard,
		Note,
		Panel,
		PasswordInput,
		PasswordStrength,
		MoreAbout,
		Problem,
		TextInput,
		Hint
	} from '$lib/components/common';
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
	import { DataRow, DataRows } from '$lib/components/common';
	import type { Verb } from '$lib/components/common/verbs';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { components } from '$lib/api/schema';
	import type { Invite } from '$lib/api/door';
	import { fetchSettingValues } from './settings';
	import { inviteLink, PUBLIC_ADDRESS_KEY, type InviteLink } from './invite-link';
	import { GREYED, momentary } from '$lib/tips/greyed';

	/* `invite_ends_at` as the server sends it, until the generated types carry it. */
	type User = components['schemas']['UserResponse'] & { invite_ends_at?: number | null };

	/* Who is being signed out everywhere, and whether the question is on screen. */
	let signingOut = $state<User | null>(null);
	let signOutOpen = $state(false);

	/* An invite link, shown once, for the guest it was made for. */
	let invited = $state<{ user: User; link: InviteLink } | null>(null);

	async function signOutEverywhere(user: User) {
		busy = user.id;
		try {
			await api.post<void>(`/auth/users/${encodeURIComponent(user.id)}/sign-out`);
			await load();
			toasts.show(`${user.username} was signed out everywhere`, { tone: 'success' });
		} catch (error) {
			toasts.show(`Couldn't sign ${user.username} out`, { tone: 'error', failure: error });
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
			toasts.show(`Couldn't create a link for ${user.username}`, { tone: 'error', failure: error });
		} finally {
			busy = null;
		}
	}

	async function copyLink() {
		if (!invited) return;
		const copied = await copyText(invited.link.link);
		toasts.show(
			copied ? 'Link copied' : "Couldn't copy the link. Select the link and copy it yourself.",
			{
				tone: copied ? 'success' : 'error'
			}
		);
	}

	/* A link made and not yet used, and when it stops working. */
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
			toasts.show(`Couldn't cancel the link for ${user.username}`, {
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
	/* Typed twice, and that is not ceremony. An admin types this password blind and then says it
	 * out loud to somebody else. */
	let newPasswordAgain = $state('');
	let creating = $state(false);
	let nameError = $state<string | undefined>(undefined);
	let passwordError = $state<string | undefined>(undefined);

	/** Which user a row-level request is in flight for, so two clicks cannot race. */
	let busy = $state<string | null>(null);

	/** The open reset form: whose password it sets, what is typed and what was refused. A new one
	 *  per opening, so nothing typed for one guest is there for the next. */
	let reset = $state<{ user: User; password: string; again: string; error?: string } | null>(null);

	/* Who is being removed, and whether the question is on screen: two things rather than one. */
	let removing = $state<User | null>(null);
	let removeOpen = $state(false);

	/* The one-click guest, and the password it was given. */
	let generated = $state<{ user: User; password: string } | null>(null);
	let generating = $state(false);

	/** Which user is being renamed, and to what. */
	let renaming = $state<User | null>(null);
	let newName = $state('');
	let renameError = $state<string | undefined>(undefined);

	/* The sheet a guest's groups are chosen in. */
	let groupSheet = $state<ReturnType<typeof AddToGroup> | null>(null);

	/* Whose grants the sub-page is open on. */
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
			toasts.show("Couldn't create a guest", { tone: 'error', failure: error });
		} finally {
			generating = false;
		}
	}

	async function copyPassword() {
		if (!generated) return;
		// Through the app's own helper rather than the browser clipboard API, which is absent on a
		// plain-http origin, which is what Sift is on a home network.
		const copied = await copyText(generated.password);
		toasts.show(
			copied ? 'Password copied' : "Couldn't copy the password. Write the password down instead.",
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
			// Their own name is on screen in the session menu, so a rename of yourself has to be
			// re-read rather than left showing the old one until the next reload.
			if (user.id === session.viewer?.id) await session.load();
			toasts.show('Guest renamed', { tone: 'success' });
		} catch (error) {
			/* The server's own words, not a sentence written here. */
			if (error instanceof ApiError && error.status === 409)
				renameError = error.detail ?? "That username can't be used.";
			else renameError = faultOr(error, "The username couldn't be saved.");
		} finally {
			busy = null;
		}
	}

	const guests = $derived(users.filter((user) => user.role === 'guest'));

	/* Everything that can be done to a guest's user, declared once. */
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
	/* A user made, turned off, removed or given a new role in another window or by another admin
	   is said on the settings bell (the auth service's `_say`); the list follows it. */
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
			// The conflict is the one refusal worth saying plainly.
			/* The server's own words, not a sentence written here. */
			if (error instanceof ApiError && error.status === 409)
				nameError = error.detail ?? "That username can't be used.";
			else if (error instanceof ApiError && error.status === 422)
				passwordError = error.detail ?? "That password doesn't meet the requirements.";
			else toasts.show("The guest couldn't be created", { tone: 'error', failure: error });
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
			toasts.show("That guest's sign-in couldn't be changed", { tone: 'error', failure: error });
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
			else form.error = faultOr(error, "The new password couldn't be saved.");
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
			toasts.show(`Couldn't delete ${user.username}`, { tone: 'error', failure: error });
		} finally {
			busy = null;
		}
	}
</script>

<section>
	<header>
		<p class="lede">
			Add guests here, who see nothing until you use Share on a file, folder, person, tag or
			Collection.
		</p>
	</header>

	{#if loadFailed}
		<Problem {failure} message="These users couldn't be loaded. Reload the page to try again." />
	{:else}
		<SettingGroup
			heading="New guest"
			help="Choose a guest's first password yourself, or send an invite link from the guest's row so the guest chooses one."
		>
			<MoreAbout
				text="Sift sends no email, so tell the guest their password yourself. A guest can change the password later only if you turn on Guests can change their own sign-in, under What guests can do."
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
							This password appears only now. If you lose the password, reset it from the guest's
							row below.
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
			<!-- The anchor of "Show what they can see", which every guest's row offers. -->
			<div id="users.grants">
				{#if guests.length === 0}
					<p class="note">No guests yet. Only you can see this library.</p>
				{:else}
					<!-- The shared row, not a hand-written one: `DataRow` opens the same declared
				     list of verbs from the three-dot menu and from a right-click, so the two
				     cannot come to mean different things, and it holds the list still while a
				     pointer is inside it. -->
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

					<p class="note">
						Turning off someone's sign-in also signs them out of every browser right away.
					</p>
				{/if}
			</div>

			{#if invited}
				<div class="apart">
					<Panel inset="lg" corner="md" floating>
						<div class="generated">
							<p class="username">Invite link for {invited.user.username}</p>
							<p class="password">{invited.link.link}</p>
							<p class="note">
								Copy the link now, because it appears only once and works once, for a week. Send it
								privately, because anyone holding the link can set {invited.user.username}'s
								password.
							</p>
							<MoreAbout text="Creating a new invite link for this guest ends this one." />
							{#if invited.link.homeOnly}
								<Note tone="caution">
									No public address is set in Privacy and Security, so this link only opens on this
									network.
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
				help="Change this guest's username, while their sign-in and what they can see stay the same."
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
					help="Set a new password when a guest forgets theirs, which signs the guest out everywhere."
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

		<!-- The rules every guest is held to, under the guests they apply to and below the one
		     guest's open form, so Rename and Reset password open beside the row they came from. -->
		<GuestRules />

		<SettingGroup heading="Your account">
			<FactRow
				label="Signed in as"
				help="Change your own password in Profile, and if you lose it, run a recovery command on the computer running Sift."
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
	consequence="Every device signed in as this guest is signed out now. The password still works, so reset the password too if another person knows it."
	confirmLabel="Sign out everywhere"
	onconfirm={() => {
		if (signingOut) void signOutEverywhere(signingOut);
	}}
/>

<ConfirmDialog
	bind:open={removeOpen}
	title={removing ? `Delete ${removing.username}?` : 'Delete this guest?'}
	consequence="This guest's sign-in, Collections and Loops are deleted, and everything stops being shared with them. Your files aren't touched."
	confirmLabel="Delete guest"
	onconfirm={() => {
		if (removing) void remove(removing);
	}}
/>

<style>
	/* The invented credentials, set apart from the form above them: this is something to read
	   and copy rather than something to fill in, and it is on screen once. */
	.generated {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.apart {
		margin-top: var(--space-3);
	}

	/* The new guest's username: a value to read out, not a heading over the card: the group's
	   heading above already says what this is. */
	.username {
		margin: 0;
		font: var(--text-body);
		font-weight: 600;
		color: var(--sift-ink);
	}

	/* Selectable in one gesture, with tabular figures. */
	.password {
		margin: 0;
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
		letter-spacing: 0.04em;
		color: var(--sift-ink);
		user-select: all;
		word-break: break-all;
	}

	/* Ordinary block flow rather than a gapped column: the space each group leaves under itself
	   then collapses with the room above the next group's heading, as it does on every pane. */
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

	/* The row's one control, dressed. */
	/* A blocked user is dimmed rather than hidden. Somebody who blocked a guest last month and
	   is wondering why they cannot get in needs to find the row, not lose it. */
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
