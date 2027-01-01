<script lang="ts">
	/* NOT ON THE GALLERY: a singleton the layout already renders, drawn only from Windows' live state in the Sift app; its shape is `ShellBanner`, drawn there. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ShellBanner from '$lib/components/common/ShellBanner.svelte';
	import { session } from '$lib/shell/session.svelte';
	import {
		COPY,
		REMIND_EVERY_MS,
		changeSaid,
		reminderOwed,
		signingBridge
	} from '$lib/settings-ui/smb-signing';

	let owed = $state(false);
	let said = $state<string | null>(null);
	let busy = $state(false);

	async function look() {
		const signing = signingBridge();
		if (!session.isAdmin || signing === null) return;
		try {
			owed = reminderOwed(await signing.smbSigning([]));
		} catch {
			owed = false;
		}
		said = null;
	}

	onMount(() => {
		void look();
		const daily = setInterval(() => void look(), REMIND_EVERY_MS);
		return () => clearInterval(daily);
	});

	async function keepOff() {
		const keep = signingBridge()?.keepSmbSigningOff;
		if (keep === null || keep === undefined) return;
		try {
			if (await keep()) owed = false;
		} catch (error) {
			said = faultOr(error, COPY.nothingChanged);
		}
	}

	async function turnBackOn() {
		const signing = signingBridge();
		if (signing === null) return;
		busy = true;
		try {
			const change = await signing.setSmbSigning(true);
			owed = change.state !== 'required';
			said = owed ? changeSaid(change) : null;
		} catch (error) {
			said = faultOr(error, COPY.nothingChanged);
		} finally {
			busy = false;
		}
	}
</script>

{#if owed && session.isAdmin}
	<ShellBanner testId="signing-reminder" wraps>
		{said ?? COPY.reminder}
		{#snippet action()}
			<span class="acts">
				<Button tone="primary" {busy} disabled={busy} onclick={() => void turnBackOn()}>
					{COPY.turnBackOn}
				</Button>
				{#if signingBridge()?.keepSmbSigningOff}
					<Button onclick={() => void keepOff()}>{COPY.keepOff}</Button>
				{/if}
				<Button onclick={() => (owed = false)} aria-label="Hide this notice">{COPY.dismiss}</Button>
			</span>
		{/snippet}
	</ShellBanner>
{/if}

<style>
	.acts {
		display: inline-flex;
		gap: var(--space-2);
	}
</style>
