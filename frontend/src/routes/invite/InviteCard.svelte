<script lang="ts" module>
	export const INVITE = {
		heading: "You're invited to Sift",
		lede: (username: string) => `You'll sign in as ${username}.`,
		looking: 'Checking the link\u2026',
		incomplete: "This link isn't complete. Ask for a new one.",
		mismatch: "The two passwords don't match.",
		failed: "Sift couldn't accept the invite. Try again."
	};
</script>

<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { goto, replaceState } from '$app/navigation';
	import { page } from '$app/state';
	import Button from '$lib/components/common/Button.svelte';
	import DoorCard from '$lib/components/common/DoorCard.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import PasswordInput from '$lib/components/common/PasswordInput.svelte';
	import PasswordStrength from '$lib/components/common/PasswordStrength.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { api, ApiError } from '$lib/api/client';
	import type { InviteLook } from '$lib/api/door';
	import { session, type Viewer } from '$lib/shell/session.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const LANDING = '/browse';

	let token = '';
	let username = $state<string | null>(null);
	let gone = $state<string | null>(null);
	let password = $state('');
	let confirmation = $state('');
	let error = $state<string | null>(null);
	let busy = $state(false);

	onMount(() => {
		token = window.location.hash.slice(1);
		if (window.location.hash) {
			replaceState(window.location.pathname + window.location.search, page.state);
		}
		if (!token) {
			gone = INVITE.incomplete;
			return;
		}
		void look();
	});

	async function look() {
		try {
			username = (await api.post<InviteLook>('/auth/invite/look', { body: { token } })).username;
		} catch (caught) {
			gone =
				caught instanceof ApiError && caught.status === 404
					? (caught.detail ?? INVITE.incomplete)
					: faultOr(caught, INVITE.failed);
		}
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		error = null;
		if (password !== confirmation) {
			error = INVITE.mismatch;
			return;
		}
		busy = true;
		try {
			const viewer = await api.post<Viewer>('/auth/invite', { body: { token, password } });
			token = '';
			session.adopt(viewer);
			await goto(LANDING);
		} catch (caught) {
			if (caught instanceof ApiError && caught.status === 404) {
				gone = caught.detail ?? INVITE.incomplete;
			} else if (caught instanceof ApiError && caught.status === 422) {
				error = caught.detail ?? "That password isn't strong enough.";
			} else {
				error = faultOr(caught, INVITE.failed);
			}
		} finally {
			busy = false;
		}
	}
</script>

{#if gone}
	<DoorCard centred heading={INVITE.heading}>
		<Problem message={gone} />
		<Button tone="ghost" full onclick={() => void goto('/login')}>Sign in</Button>
	</DoorCard>
{:else if username === null}
	<DoorCard centred heading={INVITE.heading} explain={INVITE.looking}>
		<Spinner />
	</DoorCard>
{:else}
	<DoorCard centred heading={INVITE.heading} explain={INVITE.lede(username)} onsubmit={submit}>
		{#if session.viewer}
			<Note>
				This browser is signed in as {session.viewer.username}. If you choose a password here,
				you'll sign in as {username} instead.
			</Note>
		{/if}

		<Field label="Choose a password">
			{#snippet control({ id, describedBy })}
				<PasswordInput
					{id}
					{describedBy}
					name="password"
					bind:value={password}
					autocomplete="new-password"
				/>
			{/snippet}
		</Field>

		<PasswordStrength {password} />

		<Field label="Password again">
			{#snippet control({ id, describedBy })}
				<PasswordInput
					{id}
					{describedBy}
					name="confirmation"
					bind:value={confirmation}
					autocomplete="new-password"
				/>
			{/snippet}
		</Field>

		<Problem message={error} />

		<Hint
			onlyWhy
			heading="Choose password and sign in"
			sentence={password && confirmation ? '' : GREYED.emptyBoxes}
			stretch
		>
			<Button tone="primary" type="submit" full {busy} disabled={!password || !confirmation}>
				Choose password and sign in
			</Button>
		</Hint>
		{#if session.viewer}
			<Button tone="ghost" full onclick={() => void goto(LANDING)}>
				Continue as {session.viewer.username}
			</Button>
		{/if}
	</DoorCard>
{/if}
