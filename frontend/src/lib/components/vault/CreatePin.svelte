<script lang="ts">
	/* NOT ON THE GALLERY: one of these exists, drawn by the shell's one PIN prompt, for the reason that prompt gives. */

	import { faultOr } from '$lib/api/fault';
	import Button from '$lib/components/common/Button.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import PinBox from '$lib/components/common/PinBox.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { PIN_DIGITS } from '$lib/components/common/PinBox.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { vault, vaultPrompt } from '$lib/shell/vault.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	let password = $state('');
	let pin = $state('');
	let error = $state<string | null>(null);
	let working = $state(false);

	const why = $derived(vaultPrompt.creating);

	$effect(() => {
		if (why !== null) {
			password = '';
			pin = '';
			error = null;
			working = false;
		}
	});

	const complete = $derived(password.length > 0 && pin.length === PIN_DIGITS);

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (working || !complete) return;
		working = true;
		error = null;
		try {
			const failure = await vault.setPin(pin, password);
			if (failure === 'wrong-password') {
				error = "That password isn't correct.";
				password = '';
				return;
			}
			if (failure === 'not-a-pin') {
				error = `A PIN is ${PIN_DIGITS} digits.`;
				pin = '';
				return;
			}
		} catch (caught) {
			error = faultOr(caught, "Sift isn't responding. Try again.");
			return;
		} finally {
			working = false;
		}
		vaultPrompt.creating = null;
		toasts.show('PIN saved', { tone: 'success' });
	}
</script>

<Modal
	open={why !== null}
	onOpenChange={(next) => {
		if (!next) vaultPrompt.creating = null;
	}}
	insistent
	title={why === 'longer' ? 'Choose a six-digit PIN' : 'Create a PIN'}
	description={why === 'longer'
		? 'Your new PIN needs six digits. Your current PIN is shorter, and still works until you change it.'
		: 'Hidden keeps files off your screen until you enter your PIN. Create a PIN before you hide anything.'}
>
	{#snippet children({ Cancel })}
		<form class="create" onsubmit={submit}>
			<Field
				label="Your password"
				help="Enter your password, so nobody else can change your PIN if you leave Sift open."
			>
				{#snippet control({ id, describedBy })}
					<TextInput
						{id}
						{describedBy}
						type="password"
						autocomplete="current-password"
						bind:value={password}
						disabled={momentary(working)}
					/>
				{/snippet}
			</Field>

			<Field label="New PIN" help="Six digits.">
				{#snippet control({ id, describedBy, invalid })}
					<PinBox {id} {describedBy} {invalid} bind:value={pin} disabled={momentary(working)} />
				{/snippet}
			</Field>

			{#if error}
				<p class="error" role="alert">{error}</p>
			{/if}

			<div class="buttons">
				<Cancel type="button" class="cancel">{why === 'longer' ? 'Not now' : 'Cancel'}</Cancel>
				<Hint
					onlyWhy
					heading="Save PIN"
					sentence={password === '' ? GREYED.noPassword : complete ? '' : GREYED.shortPin}
				>
					<Button tone="primary" type="submit" icon="save" disabled={working || !complete}>
						{working ? 'Saving\u2026' : 'Save PIN'}
					</Button>
				</Hint>
			</div>
		</form>
	{/snippet}
</Modal>

<style>
	.create {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}
</style>
