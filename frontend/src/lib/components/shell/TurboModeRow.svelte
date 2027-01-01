<script lang="ts">
	/* NOT ON THE GALLERY: it draws only the live queue's state, at the top of More. */
	import ActionRow from '$lib/settings-ui/ActionRow.svelte';
	import { session } from '$lib/shell/session.svelte';
	import {
		currentTurboMode,
		currentShare,
		TURBO_MODE_COPY,
		turboModeSays,
		leafDimmed,
		pressTurboMode
	} from './turbo-mode';

	const shown = $derived(currentTurboMode(session.isAdmin));
	const share = $derived(currentShare());
	let pressing = $state(false);

	async function press(): Promise<void> {
		pressing = true;
		try {
			await pressTurboMode(shown !== 'full');
		} finally {
			pressing = false;
		}
	}
</script>

{#if shown !== null}
	<div class="turbo-mode-row" class:full={shown === 'full'} class:dimmed={leafDimmed(shown)}>
		<ActionRow
			icon={shown === 'full' ? 'bolt_boost' : 'energy_savings_leaf'}
			label={turboModeSays(shown, share)}
			action={shown === 'full' ? TURBO_MODE_COPY.stepBack : TURBO_MODE_COPY.useTurbo}
			busy={pressing}
			onclick={() => void press()}
		/>
	</div>
{/if}

<style>
	.turbo-mode-row > :global(.row > .control > .press > .btn > .icon) {
		color: var(--sift-ok);
	}

	.turbo-mode-row.full > :global(.row > .control > .press > .btn > .icon) {
		color: var(--sift-warn);
	}

	.turbo-mode-row.dimmed > :global(.row > .control > .press > .btn > .icon) {
		opacity: var(--disabled-opacity);
	}
</style>
