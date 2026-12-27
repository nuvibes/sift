<script lang="ts" module>
	export const ASK_AGAIN = {
		title: 'Enter your password',
		why: "You're away from your home network, so enter your password again to make this change.",
		wrong: "That password isn't correct.",
		failed: "Sift couldn't check your password. Try again."
	};
</script>

<script lang="ts">
	/*
	 * NOT ON THE GALLERY: one for the whole app, in the layout, like the PIN box. A change refused
	 * until the password is given again (`onPasswordAsked`) waits here, and goes through once
	 * it is accepted.
	 */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { Button, Field, Modal, PasswordInput, Hint } from '$lib/components/common';
	import { api, ApiError, onPasswordAsked } from '$lib/api/client';
	import { askAgain } from '$lib/shell/ask-again.svelte';
	import { GREYED } from '$lib/tips/greyed';

	let password = $state('');
	let error = $state<string | undefined>(undefined);
	let working = $state(false);
	let sheet = $state<HTMLElement | null>(null);

	onMount(() => {
		onPasswordAsked(() => askAgain.ask());
		return () => onPasswordAsked(null);
	});

	$effect(() => {
		if (askAgain.open) {
			password = '';
			error = undefined;
			working = false;
		}
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (working || password === '') return;
		working = true;
		error = undefined;
		try {
			await api.post('/auth/again', { body: { password } });
		} catch (caught) {
			error =
				caught instanceof ApiError && caught.status === 401
					? ASK_AGAIN.wrong
					: faultOr(caught, ASK_AGAIN.failed);
			password = '';
			working = false;
			return;
		}
		password = '';
		working = false;
		askAgain.settle(true);
	}
</script>

<Modal
	bind:open={askAgain.open}
	bind:sheet
	insistent
	title={ASK_AGAIN.title}
	description={askAgain.why ?? ASK_AGAIN.why}
	onOpenChange={(open) => {
		if (!open) askAgain.settle(false);
	}}
	onOpenAutoFocus={(event) => {
		event.preventDefault();
		sheet?.querySelector('input')?.focus();
	}}
>
	{#snippet children({ Cancel })}
		<form onsubmit={submit}>
			<Field label="Password" {error}>
				{#snippet control({ id, describedBy, invalid })}
					<PasswordInput
						{id}
						{describedBy}
						{invalid}
						name="password"
						autocomplete="current-password"
						bind:value={password}
					/>
				{/snippet}
			</Field>
			<div class="buttons">
				<!-- `type="button"`, or Enter in the field would press Cancel, the form's first button. -->
				<Cancel type="button" class="cancel">Cancel</Cancel>
				<Hint onlyWhy heading="Continue" sentence={password ? '' : GREYED.noPassword}>
					<Button tone="primary" type="submit" busy={working} disabled={password === ''}>
						Continue
					</Button>
				</Hint>
			</div>
		</form>
	{/snippet}
</Modal>
