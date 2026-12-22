<script lang="ts">
	/* The first question a new copy of Sift asks: does this computer hold the library, or look
	 * at one somebody else is holding? */
	import { DoorCard, Note, Problem } from '$lib/components/common';
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import { bridge } from '$lib/bridge';

	const inTheApp = bridge.canSetUp();

	let busy = $state<'standalone' | 'client' | null>(null);
	let problem = $state<string | null>(null);

	async function choose(mode: 'standalone' | 'client') {
		if (busy !== null) return;
		busy = mode;
		problem = null;
		const settled = await bridge.chooseMode(mode);
		/* Nothing is put back on `ok`. The shell is already loading the next screen, and clearing the
		 * busy state would flash both cards live again on a window that is about to go. */
		if (settled.ok) return;
		problem = settled.refusal;
		busy = null;
	}
</script>

<svelte:head>
	<title>Sift</title>
</svelte:head>

{#if inTheApp}
	<DoorCard heading="How Sift runs">
		<Problem message={problem} />

		<div class="choices">
			<ChoiceCard
				role="button"
				name="This device"
				aside="(most common)"
				note="Choose this if your photos and videos are on this device. To open your library from your other devices too, turn on Network sharing in Settings later."
				footnote="(Choose this if you're setting up Sift for the first time.)"
				chosen={busy === 'standalone'}
				onchoose={() => void choose('standalone')}
			/>
			<ChoiceCard
				role="button"
				name="Another device"
				note="Open the library on another device that's already running Sift."
				footnote="(Only if Sift is already running on another device.)"
				chosen={busy === 'client'}
				onchoose={() => void choose('client')}
			/>
		</div>

		<!-- `inline` because it is one short line under the choice it belongs to: the mark stacked
		     above it would spend a whole row of the screen on a 16-pixel glyph. -->
		<Note>You can change your choice later with Run setup again, in Settings &gt; General.</Note>
	</DoorCard>
{:else}
	<DoorCard
		heading="This screen belongs to the Sift app"
		explain="The Sift app uses this screen to ask whether your library is on this device or another one."
	>
		<Note>
			You're looking at a Sift that's already set up, so there's nothing to choose here. To set up
			another copy, open the Sift app on the device you want it on.
		</Note>
	</DoorCard>
{/if}

<style>
	.choices {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}
</style>
