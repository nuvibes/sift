<script lang="ts">
	import Panel from '$lib/components/common/Panel.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import UnlockField from './UnlockField.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';

	let { onunlocked }: { onunlocked?: () => void } = $props();

	$effect(() =>
		explainAbsentRows((key) =>
			key === 'sites.unlock' && !session.secretsLocked
				? { because: 'Your saved keys, cookies and tunnels are already unlocked.' }
				: null
		)
	);
</script>

{#if session.secretsLocked}
	<section class="locked">
		<Panel inset="lg">
			<div class="inside">
				<SectionHeading id="sites.unlock">
					Unlock your saved keys, cookies and tunnels
				</SectionHeading>
				<p class="lede">
					Your saved stash-box keys, cookies and tunnels are locked because Sift restarted. Enter
					your password to unlock them.
				</p>

				<UnlockField {onunlocked} />
			</div>
		</Panel>
	</section>
{/if}

<style>
	.locked {
		margin-block-end: var(--space-6);
	}

	.inside {
		min-inline-size: 0;
	}

	.lede {
		margin: 0 0 var(--space-4);
	}

	.locked :global(.input) {
		inline-size: min(320px, 100%);
	}
</style>
