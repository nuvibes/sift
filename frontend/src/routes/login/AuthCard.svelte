<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { goto, preloadCode } from '$app/navigation';
	import BackButton from '$lib/components/common/BackButton.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DoorCard from '$lib/components/common/DoorCard.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import PasswordInput from '$lib/components/common/PasswordInput.svelte';
	import PasswordStrength from '$lib/components/common/PasswordStrength.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { bridge } from '$lib/bridge';
	import { api, ApiError } from '$lib/api/client';
	import { session, type Viewer } from '$lib/shell/session.svelte';

	interface Props {
		mode: 'setup' | 'login';
	}

	let { mode }: Props = $props();

	const canGoBack = $derived(mode === 'setup' && bridge.canSetUp());

	let username = $state('');
	let password = $state('');
	let confirmation = $state('');
	let codeAsked = $state(false);
	let code = $state('');
	let error = $state<string | null>(null);
	type Box = 'password' | 'confirmation' | 'code';
	let about = $state<Box | null>(null);
	const under = (box: Box) => (phoneWidth.yes && about === box ? (error ?? undefined) : undefined);
	let busy = $state(false);

	const LANDING = '/browse';
	onMount(() => {
		preloadCode(LANDING).catch(() => undefined);
	});

	const heading = $derived(mode === 'setup' ? 'Create your Sift admin account' : 'Sign in');
	const action = $derived(mode === 'setup' ? 'Create account' : 'Sign in');

	async function goBack() {
		if (busy) return;
		busy = true;
		error = null;
		const settled = await bridge.setupBack();
		if (settled.ok) return;
		error = settled.refusal;
		busy = false;
	}

	function refusal(caught: unknown): string {
		if (!(caught instanceof ApiError)) return "Sift couldn't be reached. Try again.";
		if (caught.status === 422 && mode === 'setup') {
			return caught.detail ?? "That password isn't strong enough.";
		}
		if (caught.status === 409) return 'This Sift already has an admin. Sign in instead.';
		if (caught.status === 429 && mode === 'login') {
			return (
				caught.detail ??
				'A sign-in for that username is already being checked. Try again in a moment.'
			);
		}
		if (mode === 'login') return 'Incorrect username or password.';
		return caught.message;
	}

	async function showBox(): Promise<void> {
		if (!phoneWidth.yes || about === null) return;
		await tick();
		document.querySelector<HTMLInputElement>(`input[name="${about}"]`)?.focus();
	}

	async function submit(event: Event) {
		event.preventDefault();
		error = null;
		about = null;

		if (mode === 'setup' && password !== confirmation) {
			error = "The two passwords don't match.";
			about = 'confirmation';
			await showBox();
			return;
		}

		busy = true;
		try {
			const body = codeAsked ? { username, password, code } : { username, password };
			const viewer = await api.post<Viewer>(mode === 'setup' ? '/auth/setup' : '/auth/login', {
				body
			});
			session.adopt(viewer);
			await goto(LANDING);
		} catch (caught) {
			if (caught instanceof ApiError && caught.codeAsked && mode === 'login') {
				error = codeAsked || caught.status === 429 ? (caught.detail ?? caught.message) : null;
				about = 'code';
				codeAsked = true;
				code = '';
			} else {
				error = refusal(caught);
				const refused = mode === 'setup' ? 422 : 401;
				about = caught instanceof ApiError && caught.status === refused ? 'password' : null;
			}
		} finally {
			busy = false;
		}
		if (codeAsked) {
			await tick();
			document.querySelector<HTMLInputElement>('input[name="code"]')?.focus();
		} else await showBox();
	}
</script>

<DoorCard {heading} drawHeading={mode === 'setup'} centred pinned onsubmit={submit}>
	<Field label="Username">
		{#snippet control({ id, describedBy })}
			<TextInput
				{id}
				type="text"
				name="username"
				bind:value={username}
				{describedBy}
				autocomplete="username"
				autofocus
				autocapitalize="none"
				spellcheck="false"
				required
			/>
		{/snippet}
	</Field>

	<Field label="Password" error={under('password')}>
		{#snippet control({ id, describedBy, invalid })}
			<PasswordInput
				{id}
				{describedBy}
				{invalid}
				name="password"
				bind:value={password}
				autocomplete={mode === 'setup' ? 'new-password' : 'current-password'}
			/>
		{/snippet}
	</Field>

	{#if codeAsked}
		<Field
			label="Code"
			help="Enter the code from your authenticator app, or a backup code."
			error={under('code')}
		>
			{#snippet control({ id, describedBy, invalid })}
				<TextInput
					{id}
					{describedBy}
					{invalid}
					type="text"
					name="code"
					bind:value={code}
					inputmode="numeric"
					autocomplete="one-time-code"
					autocapitalize="none"
					spellcheck="false"
					autofocus
					required
				/>
			{/snippet}
		</Field>
	{/if}

	{#if mode === 'setup'}
		<PasswordStrength {password} />

		<Field label="Password again" error={under('confirmation')}>
			{#snippet control({ id, describedBy, invalid })}
				<PasswordInput
					{id}
					{describedBy}
					{invalid}
					name="confirmation"
					bind:value={confirmation}
					autocomplete="new-password"
				/>
			{/snippet}
		</Field>

		<Note tone="caution">
			The admin can see and change everything in Sift, so don't share this password. To let someone
			else use Sift, add them as a guest later in Settings &gt; User Management.
		</Note>
	{/if}

	<Problem message={about !== null && under(about) ? null : error} />

	<Button tone="primary" type="submit" full {busy}>{action}</Button>

	{#if canGoBack}
		<BackButton label="Where Sift keeps your data" onback={() => void goBack()} />
	{/if}
</DoorCard>
