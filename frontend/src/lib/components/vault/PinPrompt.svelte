<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import Button from '$lib/components/common/Button.svelte';
	import PinBox from '$lib/components/common/PinBox.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	/* NOT ON THE GALLERY: one of these exists, in the layout, for the whole application, for the same reason as the app's one toast host and its settings panel. */

	import Modal from '$lib/components/common/Modal.svelte';
	import CreatePin from './CreatePin.svelte';
	import { motion } from '$lib/shell/motion.svelte';
	import { vault, type UnlockFailure } from '$lib/shell/vault.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		onunlocked?: () => void;
		reason?: string | null;
	}

	let { open = $bindable(false), onunlocked, reason = null }: Props = $props();

	const said = $derived(
		reason
			? {
					title: reason,
					description:
						'Enter your PIN to continue. Your hidden files will be visible until Hidden is locked again.'
				}
			: {
					title: 'Unlock Hidden',
					description:
						"Enter your PIN to see your hidden files. They'll be visible until Hidden is locked again. Hidden files are only hidden from your eyes and don't have an effect on visibility for other users."
				}
	);

	let pin = $state('');
	let error = $state<string | null>(null);
	let working = $state(false);
	let pinInput = $state<HTMLInputElement | null>(null);

	let sheet = $state<HTMLElement | null>(null);

	function refuse() {
		if (!sheet || motion.reduced) return;
		sheet.animate(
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

	$effect(() => {
		if (open) {
			pin = '';
			error = null;
			working = false;
		}
	});

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (working || pin.length === 0) return;
		working = true;
		error = null;
		let failure: UnlockFailure | null;
		try {
			failure = await vault.unlock(pin);
		} catch (caught) {
			error = faultOr(caught, "Sift couldn't be reached. Try again.");
			pin = '';
			working = false;
			return;
		}
		working = false;
		if (failure === 'wrong-pin') {
			error = 'Incorrect PIN.';
			pin = '';
			refuse();
			return;
		}
		if (failure === 'too-many-attempts') {
			error = 'Too many attempts. Wait a few minutes and try again.';
			pin = '';
			refuse();
			return;
		}
		open = false;
		onunlocked?.();
	}
</script>

<Modal
	bind:open
	bind:sheet
	insistent
	title={said.title}
	description={said.description}
	onOpenAutoFocus={(event) => {
		event.preventDefault();
		pinInput?.focus();
	}}
>
	{#snippet children({ Cancel })}
		<form onsubmit={submit}>
			<PinBox
				bind:element={pinInput}
				label="PIN"
				invalid={Boolean(error)}
				bind:value={pin}
				disabled={momentary(working)}
			/>

			{#if error}
				<p class="error" role="alert">{error}</p>
			{/if}

			<div class="buttons">
				<!-- quirk: Enter in a field presses the form's first button, unless that button has type="button" -->
				<Cancel type="button" class="cancel">Cancel</Cancel>
				<Hint onlyWhy heading="Show" sentence={pin.length > 0 ? '' : GREYED.noPin}>
					<Button tone="primary" type="submit" disabled={working || pin.length === 0}>
						{working ? 'Checking\u2026' : 'Show'}
					</Button>
				</Hint>
			</div>
		</form>
	{/snippet}
</Modal>

<CreatePin />

<style>
	.error {
		margin: var(--space-2) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}
</style>
