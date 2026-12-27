<script lang="ts">
	/* Signing on network shares on Settings > Performance: drawn only in the Sift app's window on
	 * the PC running Sift, on Windows, for an admin, and only when a library folder is on a network
	 * share. Elsewhere nothing is drawn. Windows' state is read live each time. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import { askAgain } from '$lib/shell/ask-again.svelte';
	import SmbSigningView from './SmbSigningView.svelte';
	import {
		COPY,
		changeSaid,
		libraryFolders,
		signingBridge,
		type SigningReport
	} from './smb-signing';

	let report = $state<SigningReport | null>(null);
	let said = $state<string | null>(null);
	let busy = $state(false);

	onMount(() => {
		const signing = signingBridge();
		if (!session.isAdmin || signing === null) return;
		void (async () => {
			try {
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
{/if}
