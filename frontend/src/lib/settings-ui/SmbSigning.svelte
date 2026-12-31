<script lang="ts">
	/* Signing on network shares on Settings > Performance: changed only in the Sift app's window on
	 * the computer running Sift, on Windows, for an admin, and only when a library folder is on a network
	 * share. Any other window of an admin's says where to set it, while the app there offers it.
	 * Windows' state is read live each time. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import { askAgain } from '$lib/shell/ask-again.svelte';
	import FactRow from './FactRow.svelte';
	import SmbSigningView from './SmbSigningView.svelte';
	import {
		COPY,
		changeSaid,
		libraryFolders,
		setInTheAppThere,
		signingBridge,
		type SigningReport
	} from './smb-signing';

	let report = $state<SigningReport | null>(null);
	let elsewhere = $state(false);
	let said = $state<string | null>(null);
	let busy = $state(false);

	onMount(() => {
		const signing = signingBridge();
		if (!session.isAdmin) return;
		void (async () => {
			try {
				if (signing === null) {
					elsewhere = await setInTheAppThere();
					return;
				}
				report = await signing.smbSigning(await libraryFolders());
			} catch {
				report = null;
			}
		})();
	});

	async function turn(on: boolean) {
		const signing = signingBridge();
		if (signing === null || report === null) return;
		busy = true;
		try {
			/* Off asks for the password every time; the desktop app checks it was given just now. */
			if (!on && !(await askAgain.ask(COPY.passwordWhy))) {
				said = COPY.nothingChanged;
				return;
			}
			const change = await signing.setSmbSigning(on);
			said = changeSaid(change);
			const shown = report;
			report = (await signing.smbSigning(await libraryFolders())) ?? {
				...shown,
				state: change.state
			};
		} catch (error) {
			said = faultOr(error, COPY.nothingChanged);
		} finally {
			busy = false;
		}
	}
</script>

{#if report?.shares && session.isAdmin}
	<SmbSigningView {report} {said} {busy} onturn={(on) => void turn(on)} />
{:else if elsewhere && session.isAdmin}
	<div class="elsewhere" data-testid="smb-signing-elsewhere">
		<FactRow label={COPY.heading} fact={COPY.inTheApp} disclosure={COPY.what} stacked />
	</div>
{/if}

<style>
	/* The same step from the drives above as the row it stands for. */
	.elsewhere {
		margin-block-start: var(--space-4);
	}
</style>
