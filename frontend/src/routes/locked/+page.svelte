<script lang="ts">
	/* LIVE: nothing moves it (the lock screen reads who is signed in once, and unlocking leaves it) */
	import { faultOr } from '$lib/api/fault';
	import { onMount, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import Button from '$lib/components/common/Button.svelte';
	import DoorCard from '$lib/components/common/DoorCard.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import PinBox from '$lib/components/common/PinBox.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import { api, ApiError } from '$lib/api/client';
	import { motion } from '$lib/shell/motion.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { theme } from '$lib/theme/theme.svelte';
	import type { components } from '$lib/api/schema';

	let pin = $state('');
	let password = $state('');
	let error = $state<string | null>(null);
	let busy = $state(false);
	let pinInput = $state<HTMLInputElement | null>(null);
	let passwordInput = $state<HTMLInputElement | null>(null);

	let card = $state<HTMLElement | null>(null);

	let usingPin = $state(false);
	let pinOffered = $state(false);

	onMount(() => {
		void (async () => {
			try {
				const me = await api.get<components['schemas']['ViewerResponse']>('/auth/me');
				pinOffered = me.pin_unlock_offered;
				usingPin = pinOffered;
			} catch {}
			await tick();
			(usingPin ? pinInput : passwordInput)?.focus();
		})();
	});

	function refuse() {
		if (!card || motion.reduced) return;
		card.animate(
			[
				{ transform: 'translateX(0)' },
				{ transform: 'translateX(-6px)' },
				{ transform: 'translateX(5px)' },
				{ transform: 'translateX(-3px)' },
				{ transform: 'translateX(0)' }
			],
			{ duration: 220, easing: 'ease-in-out' }
		);
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (busy || (usingPin ? pin : password).length === 0) return;
		busy = true;
		error = null;
		try {
			if (usingPin) await api.post('/auth/unlock', { body: { pin } });
			else await api.post('/auth/unlock/password', { body: { password } });
			window.location.replace('/browse');
		} catch (caught) {
			pin = '';
			password = '';
			if (usingPin && caught instanceof ApiError && caught.status === 403) {
				error = caught.detail ?? 'Use your password to unlock Sift from here.';
				pinOffered = false;
				usingPin = false;
			} else if (caught instanceof ApiError && caught.status === 429) {
				error = 'Too many attempts. Wait a few minutes, or sign out and use your password.';
			} else if (caught instanceof ApiError && caught.status === 401) {
				error = usingPin ? 'Incorrect PIN.' : 'Incorrect password.';
			} else {
				error = faultOr(caught, "Sift couldn't be unlocked. Try again.");
			}
			refuse();
			await tick();
			(usingPin ? pinInput : passwordInput)?.focus();
		} finally {
			busy = false;
		}
	}

	async function signOut() {
		try {
			await api.post('/auth/logout');
		} catch {}
		session.forget();
		theme.forget();
		await goto('/login', { replace: true });
	}
</script>

<svelte:head>
	<title>Sift is locked</title>
</svelte:head>

<DoorCard heading="Locked" centred bind:element={card} onsubmit={submit}>
	{#if usingPin}
		<Field label="PIN">
			{#snippet control({ id, describedBy })}
				<PinBox {id} bind:element={pinInput} bind:value={pin} {describedBy} />
			{/snippet}
		</Field>
	{:else}
		<Field label="Password">
			{#snippet control({ id, describedBy })}
				<TextInput
					{id}
					bind:element={passwordInput}
					type="password"
					name="password"
					bind:value={password}
					{describedBy}
					autocomplete="current-password"
					required
				/>
			{/snippet}
		</Field>
	{/if}

	{#if error}
		<p class="error" role="alert">{error}</p>
	{/if}

	<Button type="submit" tone="primary" full {busy}>Unlock</Button>

	{#if pinOffered}
		<Button
			tone="link"
			onclick={() => {
				usingPin = !usingPin;
				error = null;
				pin = '';
				password = '';
			}}
		>
			{usingPin ? 'Unlock with your password instead' : 'Unlock with your PIN instead'}
		</Button>
	{/if}

	<Button tone="link" onclick={signOut}>Sign out instead</Button>
</DoorCard>

<style>
	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}
</style>
