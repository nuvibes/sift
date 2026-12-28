<script lang="ts">
	/* The signed-out screen: one card, centred, on an empty page. */
	import { onMount, tick } from 'svelte';
	import { goto, preloadCode } from '$app/navigation';
	import {
		BackButton,
		Button,
		DoorCard,
		Field,
		Note,
		PasswordInput,
		PasswordStrength,
		Problem,
		TextInput
	} from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { bridge } from '$lib/bridge';
	import { api, ApiError } from '$lib/api/client';
	import { session, type Viewer } from '$lib/shell/session.svelte';

	interface Props {
		/** 'setup' creates the one admin; 'login' signs in to an existing account. */
		mode: 'setup' | 'login';
	}

	let { mode }: Props = $props();

	/* Whether there is a question BEHIND this one. */
	const canGoBack = $derived(mode === 'setup' && bridge.canSetUp());

	let username = $state('');
	let password = $state('');
	let confirmation = $state('');
	/* Asked for only when the server says a code is needed (`ApiError.codeAsked`). */
	let codeAsked = $state(false);
	let code = $state('');
	let error = $state<string | null>(null);
	/* The box a refusal is about, by its name: on a phone the sentence stands under that box. */
	type Box = 'password' | 'confirmation' | 'code';
	let about = $state<Box | null>(null);
	const under = (box: Box) => (phoneWidth.yes && about === box ? (error ?? undefined) : undefined);
	let busy = $state(false);

	/* Where an accepted form lands: its code is fetched while the form is filled in, not after. */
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
		/* Nothing is put back on `ok`: the shell is already drawing the question before this one. */
		if (settled.ok) return;
		error = settled.refusal;
		busy = false;
	}

	/* What a refused setup or sign-in says. */
	function refusal(caught: unknown): string {
		if (!(caught instanceof ApiError)) return "Sift couldn't be reached. Try again.";
		if (caught.status === 422 && mode === 'setup') {
			// The server owns the password policy; it says what is wrong with this one.
			return caught.detail ?? "That password isn't strong enough.";
		}
		if (caught.status === 409) return 'This Sift already has an admin. Sign in instead.';
		if (caught.status === 429 && mode === 'login') {
			// Not a refusal: another sign-in for this name is still being checked.
			return (
				caught.detail ??
				'A sign-in for that username is already being checked. Try again in a moment.'
			);
		}
		/* One sentence for every way a sign-in can fail, and it is deliberately vague. */
		if (mode === 'login') return 'Incorrect username or password.';
		return caught.message;
	}

	/* On a phone the box and the words under it can be off the screen, so the box takes the focus. */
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
				/* The first ask is the field appearing; a code refused says so. */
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
			/* `autofocus` gives way to the field the form was sent from. */
			await tick();
			document.querySelector<HTMLInputElement>('input[name="code"]')?.focus();
		} else await showBox();
		/* WHAT WAS TYPED IS KEPT WHEN THE ATTEMPT FAILED. */
	}
</script>

<!-- The heading is DRAWN on the setup side only. "Sign in" over two fields and a button reading
     "Sign in" is the same word twice; "Create your Sift admin account" says what the button
     cannot. It is still the page's h1 either way. See `drawHeading`. -->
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
		<!-- Letters too: a backup code is typed here as well, so `numeric` is a keyboard hint only. -->
		<Field
			label="Code"
			help="From your authenticator app, or one of your backup codes."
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
		<!-- Only while one is being CHOSEN. On a sign-in the password already exists and the
		     server is about to say whether it is right, so a meter would be commentary on
		     something nobody can change from here. -->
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

		<!--
			Under the password it is about, where it is read while the password is being chosen.
		-->
		<Note tone="caution">
			Keep this username and password to yourself, because this account can see and change
			everything in Sift. To let another person in, add them as a guest later, in Settings > User
			Management.
		</Note>
	{/if}

	<!-- The form's answer, in the one shape every screen says a refusal in, announced, because
	     somebody using a screen reader has no other way to know the form came back with something
	     to say. -->
	<Problem message={about !== null && under(about) ? null : error} />

	<!-- Busy the way every button is busy: the spinner beside the same words, which stay, because
	     "what did I just press" is the question a spinner alone cannot answer. As wide as the fields
	     above it, the one shape the door's press has on every card that opens Sift. -->
	<Button tone="primary" type="submit" full {busy}>{action}</Button>

	{#if canGoBack}
		<!-- Step one of five, with a way back to the two questions before it. -->
		<BackButton label="Where Sift keeps your data" onback={() => void goBack()} />
	{/if}
</DoorCard>
